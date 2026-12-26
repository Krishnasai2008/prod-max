import os
import plistlib
import struct
import tempfile
import threading
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from pm import accuracy, api, client, demo, launcher, web
from pm.db import connect, default_path
from tests.helpers import CliCase

NOW = datetime(2026, 11, 9, 10)


class Home(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.home = Path(d.name)
        for patch in (mock.patch("pathlib.Path.home", return_value=self.home), mock.patch("pm.service._pm", return_value='/x y/"p$m%'),
                      mock.patch.dict(os.environ, {"XDG_DATA_HOME": "", "APPDATA": str(self.home / "roaming")})):
            patch.start()
            self.addCleanup(patch.stop)

    def on(self, system):
        for name in ("windows", "mac"):
            patch = mock.patch(f"pm.system.{name}", return_value=name == system)
            patch.start()
            self.addCleanup(patch.stop)


class TestIcon(Home):
    def test_linux(self):
        self.on("linux")
        entry = launcher.add()
        self.assertTrue(launcher.added())
        self.assertIn('Exec="/x y/\\\\"p\\\\$m%%" app\n', entry.read_text())
        self.assertTrue((self.home / ".local/share/icons/hicolor/scalable/apps/prod-max.svg").is_file())
        self.assertTrue(launcher.remove())
        self.assertFalse(launcher.remove())

    def test_mac(self):
        self.on("mac")
        app = launcher.add()
        launcher.add()  # a second time replaces it
        with open(app / "Contents/Info.plist", "rb") as f:
            self.assertEqual(plistlib.load(f)["CFBundleExecutable"], "pm")
        self.assertIn("""exec '/x y/"p$m%' app""", (app / "Contents/MacOS/pm").read_text())
        icon = (app / "Contents/Resources/pm.icns").read_bytes()
        self.assertEqual((icon[:4], struct.unpack(">I", icon[4:8])[0]), (b"icns", len(icon)))
        self.assertTrue(launcher.remove())
        self.assertFalse(app.exists())

    def test_windows_hands_the_paths_over_as_data(self):
        self.on("windows")

        def shell(argv, env, **_):
            Path(env["PM_LNK"]).write_bytes(b"lnk")
            self.assertNotIn(str(self.home), " ".join(argv))
            self.assertTrue(Path(env["PM_ICON"]).read_bytes()[22:].startswith(b"\x89PNG"))
            return mock.Mock(returncode=0, stderr=b"")
        with mock.patch("pm.system.data_dir", return_value=self.home / "data"), \
                mock.patch("pm.launcher.shutil.which", return_value="powershell"), mock.patch("pm.launcher.subprocess.run", side_effect=shell) as run:
            self.assertEqual(launcher.add().name, "pm.lnk")
            run.side_effect = None
            run.return_value = mock.Mock(returncode=1, stderr=b"denied")
            with self.assertRaisesRegex(ValueError, "denied"):
                launcher.add()


class TestStart(unittest.TestCase):
    def start(self, pings, installed=False):
        with mock.patch("pm.client.ping", side_effect=pings), mock.patch("pm.service.installed", return_value=installed), \
                mock.patch("pm.service.start", return_value=True) as service, mock.patch("pm.system.background") as background, \
                mock.patch("pm.client.time.sleep"):
            return launcher.start(8321), service.called, background.called

    def test_only_what_is_needed(self):
        self.assertEqual(self.start([True]), ("http://127.0.0.1:8321", False, False))
        self.assertEqual(self.start([False, False, True]), ("http://127.0.0.1:8321", False, True))
        self.assertEqual(self.start([False, True, True], installed=True), ("http://127.0.0.1:8321", True, False))

    def test_it_gives_up(self):
        with mock.patch("pm.client.time.monotonic", side_effect=[0, 99]), self.assertRaisesRegex(ValueError, "didn't start"):
            self.start([False, False])


class TestStop(CliCase):
    def test_the_app_can_be_asked_to_stop(self):
        port = demo.free_port()
        app = threading.Thread(target=web.serve, args=(default_path(), port, datetime.now), daemon=True)
        app.start()
        url = f"http://127.0.0.1:{port}"
        self.assertTrue(client.wait(url))
        with self.assertRaises(HTTPError) as refused:
            urlopen(Request(f"{url}/api/quit", data=b"{}", headers={"Content-Type": "application/json"}), timeout=5)
        refused.exception.close()
        self.assertEqual(refused.exception.code, 401)
        self.assertIn("the app is stopped", self.pm("app", "--stop", "--port", str(port))[1])
        app.join(10)
        self.assertFalse(app.is_alive())
        self.assertIn("isn't running", self.pm("app", "--stop", "--port", str(port))[1])

    def test_the_service_commands_reach_an_app_that_was_only_opened(self):
        with mock.patch("pm.service.installed", return_value=False), mock.patch("pm.cli.app._ping", return_value=True), \
                mock.patch("pm.launcher.stop") as stop, mock.patch("pm.launcher.start") as start:
            self.assertIn("restarted the app", self.pm("service", "restart", "ui")[1])
            start.assert_called_once()
            self.assertIn("stopped the app", self.pm("service", "stop", "ui")[1])
            self.assertEqual((stop.call_count, start.call_count), (2, 1))


class TestDemo(CliCase):
    def test_a_term_that_shows_every_part_and_leaves_no_trace(self):
        mine = default_path()
        with demo.folder(None, NOW) as path:
            self.assertEqual(Path(default_path()), path)
            conn = connect(path)
            try:
                state = api.state(conn, NOW)
                self.assertTrue(state["demo"])
                self.assertIsNone(state["guide"])
                self.assertGreater(state["reviews_due"], 0)
                self.assertGreater(max(t["p_late"] for t in state["tasks"]), 0.1)
                a = accuracy.measure(conn, NOW.date())
                self.assertEqual((a.n, a.slipped, a.verdict), (12, 2, "fits"))
                self.assertLess(a.pms, a.yours)
            finally:
                conn.close()
        self.assertFalse(path.parent.exists())
        self.assertEqual(default_path(), mine)
        self.assertFalse(Path(mine).exists())

    def test_the_example_program_starts_and_lets_you_in(self):
        self.addCleanup(setattr, demo, "_running", None)
        link = demo.launch()
        started, url, path = demo._running
        self.addCleanup(started.wait, 20)
        self.addCleanup(started.terminate)
        self.assertRegex(link, r"^http://127\.0\.0\.1:\d+/\?code=")
        self.assertTrue(demo.launch().startswith(url), "the one that runs is used again")
        self.assertIs(demo._running[0], started)
        self.assertNotEqual(path.parent, Path(default_path()).parent)

    def test_unused_it_closes_itself(self):
        done = threading.Thread(target=web.serve, args=(f"{self.d.name}/x.db", demo.free_port(), datetime.now), kwargs={"idle": 0.2}, daemon=True)
        done.start()
        done.join(15)
        self.assertFalse(done.is_alive())


class TestCommands(CliCase):
    def test_app_opens_what_runs(self):
        with mock.patch("pm.launcher.start", return_value="http://127.0.0.1:8321"), mock.patch("pm.client.post", return_value={"code": "c"}), \
                mock.patch("pm.cli.app.webbrowser.open", return_value=True) as browser:
            self.assertEqual(self.pm("app")[0], 0)
        self.assertIn("code=", browser.call_args.args[0])

    def test_the_icon(self):
        with mock.patch("pm.launcher.add", return_value=Path("/x/pm.app")), mock.patch("pm.launcher.remove", return_value=False):
            self.assertIn("pm.app", self.pm("app", "--add")[1])
            self.assertIn("no icon", self.pm("app", "--remove")[1])


class TestGuide(unittest.TestCase):
    def test_steps_follow_what_you_do(self):
        conn = connect(":memory:")
        self.addCleanup(conn.close)

        def done():
            return [s["id"] for s in api.state(conn, NOW)["guide"] if s["done"]]
        self.assertEqual(done(), [])
        api.handle(conn, "POST", "/api/tasks", {}, {"title": "x", "est": "1h", "due": "+2"}, NOW)
        self.assertEqual(done(), ["due"])
        api.handle(conn, "POST", "/api/tasks/1/start", {}, {}, NOW)
        self.assertEqual(done(), ["due", "timer"])
        api.handle(conn, "POST", "/api/guide/close", {}, {}, NOW)
        self.assertIsNone(api.state(conn, NOW)["guide"])

    def test_the_client_waits_no_longer_than_asked(self):
        with mock.patch("pm.client.ping", return_value=False), mock.patch("pm.client.time.sleep"), \
                mock.patch("pm.client.time.monotonic", side_effect=[0, 1, 6]):
            self.assertFalse(client.wait("http://127.0.0.1:1", 5))


if __name__ == "__main__":
    unittest.main()
