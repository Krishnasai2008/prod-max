import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pm import service
from pm.db import SEEN, connect, default_path, set_setting
from tests.helpers import CliCase


class FakeRegistry:
    HKEY_CURRENT_USER, KEY_SET_VALUE, REG_SZ = 1, 2, 1

    def __init__(self):
        self.values = {}

    def CreateKeyEx(self, *_):
        return self

    OpenKey = CreateKeyEx

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def SetValueEx(self, _key, name, _zero, _kind, value):
        self.values[name] = value

    def QueryValueEx(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        return self.values[name], 1

    def DeleteValue(self, _key, name):
        if name not in self.values:
            raise FileNotFoundError(name)
        del self.values[name]


class TestWindows(CliCase):
    def setUp(self):
        super().setUp()
        self.registry = FakeRegistry()
        for patch in (mock.patch("sys.platform", "win32"), mock.patch("pm.service._registry", lambda: self.registry)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_the_command_has_no_console_and_survives_spaces(self):
        folder = Path(self.d.name) / "Ana Díaz"
        folder.mkdir()
        python = folder / "python.exe"
        self.assertEqual(service.windows_command("pm-watch", str(python)), f'"{python}" -I -m pm watch')
        (folder / "pythonw.exe").touch()
        self.assertEqual(service.windows_command("pm-ui", str(python)),
                         f'"{folder / "pythonw.exe"}" -I -m pm ui --no-open')

    def test_install_status_stop_and_remove(self):
        with mock.patch("pm.service.subprocess.Popen") as popen, mock.patch("pm.service._call", return_value=True), \
                mock.patch("pm.service.shutil.which", return_value="powershell.exe"), \
                mock.patch("pm.cli.app._ping", return_value=False):
            code, out = self.pm("watch", "--install")
            self.assertEqual((code, out), (0, "pm-watch starts when you sign in to Windows\nstarted pm-watch\n"))
            popen.assert_called_once()
            self.assertIn("-m pm watch", self.registry.values["pm-watch"])
            _, out = self.pm("service", "status")
            self.assertIn("pm-watch  not running, starts at login", out)
            self.assertIn("pm-ui     not running, doesn't start at login", out)
            self.assertEqual(self.pm("service", "stop", "watch"), (0, "stopped pm-watch\n"))
            self.assertEqual(self.pm("service", "remove", "watch"), (0, "removed pm-watch\n"))
            self.assertEqual(self.registry.values, {})
            self.assertIn("isn't installed", self.pm("service", "start", "watch")[1])


@mock.patch("sys.platform", "linux")
class TestLinux(CliCase):
    def env(self):
        return mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": self.d.name, "PATH": '/a b:/50%:/q"q'})

    def test_install_starts_it_and_keeps_the_path(self):
        with self.env(), mock.patch("pm.service._call", return_value=True) as call, \
                mock.patch("pm.service.shutil.which", return_value="/x y/pm"):
            _, out = self.pm("service", "install", "watch")
            unit = (Path(self.d.name) / "systemd/user/pm-watch.service").read_text()
            self.assertTrue(out.endswith("started pm-watch\n"))
            self.assertIn('ExecStart="/x y/pm" watch\n', unit)
            self.assertIn('Environment="PATH=/a b:/50%%:/q\\"q"\n', unit)
            self.assertEqual(call.call_args_list[-1].args[0], ["systemctl", "--user", "restart", "pm-watch"])
            self.assertEqual(self.pm("service", "remove", "watch")[1], "removed pm-watch\n")
            self.assertFalse(service.installed("pm-watch"))

    def test_a_stopped_daemon_does_not_read_as_running(self):
        with self.env(), mock.patch("pm.service._call", return_value=True), \
                mock.patch("pm.service.shutil.which", return_value="/x/pm"), mock.patch("pm.cli.app._ping", return_value=False):
            self.pm("service", "install", "watch")
            c = connect(default_path())
            set_setting(c, SEEN, "2026-11-09T09:59:55")
            c.commit()
            c.close()
            self.assertIn("pm-watch  running", self.pm("service", "status")[1])
            self.pm("service", "stop", "watch")
            self.assertIn("pm-watch  not running, starts at login", self.pm("service", "status")[1])
            self.assertIn("last seen 2026-11-09 09:57", self.pm("doctor")[1])

    def test_without_systemd_it_says_how(self):
        with self.env(), mock.patch("pm.service._call", return_value=False), \
                mock.patch("pm.service.shutil.which", return_value="/x/pm"):
            self.assertIn("start it: systemctl --user", self.pm("service", "install", "ui")[1])
            self.assertEqual(self.pm("service", "start", "ui"), (1, "error: couldn't start pm-ui\n"))


@unittest.skipUnless(os.name == "nt", "Windows only")
class TestRealWindows(unittest.TestCase):
    """On a real Windows: the login entry, the windowless process, and stopping it."""

    def alive(self):
        script = ("@(Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | "
                  "Where-Object { $_.CommandLine -like '*-I -m pm watch*' }).Count")
        return int(subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                                  text=True).stdout.strip() or 0)

    def test_install_run_and_remove(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d, \
                mock.patch.dict(os.environ, {"PM_DB": str(Path(d) / "pm.db"), "LOCALAPPDATA": d}):
            self.assertTrue(Path(sys.executable).with_name("pythonw.exe").is_file())
            try:
                self.assertEqual(service.install("pm-watch")[-1], "started pm-watch")
                self.assertTrue(service.installed("pm-watch"))
                deadline = time.monotonic() + 60
                while not (Path(d) / "pm.db").exists() and time.monotonic() < deadline:
                    time.sleep(0.5)
                self.assertTrue((Path(d) / "pm.db").exists(), "the daemon never made its database")
                self.assertGreater(self.alive(), 0)
            finally:
                self.assertTrue(service.uninstall("pm-watch"))
            time.sleep(2)
            self.assertEqual(self.alive(), 0)
            self.assertFalse(service.installed("pm-watch"))


if __name__ == "__main__":
    unittest.main()
