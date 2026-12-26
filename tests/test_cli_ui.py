import os
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import HTTPError

from pm import key
from tests.helpers import CliCase


def _ping(body=b'{"pm": true}'):
    urlopen = mock.MagicMock()
    urlopen.return_value.__enter__.return_value.read.side_effect = [body, b'{"code": "abc"}']
    return urlopen


def _serve(_db, port, _now, ready):
    ready(f"http://127.0.0.1:{port}/?code=xyz")
    return 0


class TestCliUi(CliCase):
    def test_ui_serves_and_opens_the_default_address(self):
        with mock.patch("pm.cli.app.serve", side_effect=_serve) as serve, \
                mock.patch("pm.cli.app.webbrowser.open") as opened:
            code, out = self.pm("ui")
        self.assertEqual((code, out), (0, "pm ui on http://127.0.0.1:8321\n"))
        self.assertEqual(serve.call_args.args[1], 8321)
        opened.assert_called_once_with("http://127.0.0.1:8321/?code=xyz")

    def test_no_open_and_a_custom_port(self):
        with mock.patch("pm.cli.app.serve", side_effect=_serve) as serve, \
                mock.patch("pm.cli.app.webbrowser.open") as opened:
            code, out = self.pm("ui", "--no-open", "--port", "9000")
        self.assertEqual((code, out), (0, "pm ui on http://127.0.0.1:9000\n"))
        self.assertEqual(serve.call_args.args[1], 9000)
        opened.assert_not_called()

    def test_a_port_outside_the_range_is_rejected_by_argparse(self):
        for port in ("80", "70000", "abc"):
            with self.subTest(port=port), self.assertRaises(SystemExit) as caught:
                self.pm("ui", "--port", port)
            self.assertEqual(caught.exception.code, 2)

    def test_already_running_opens_the_page_and_exits_zero(self):
        probe = _ping()
        with mock.patch("pm.cli.app.serve", side_effect=OSError), \
                mock.patch("pm.cli.app.urlopen", probe), \
                mock.patch("pm.cli.app.webbrowser.open") as opened:
            code, out = self.pm("ui")
        self.assertEqual(code, 0)
        self.assertEqual(out, "pm ui is already running: http://127.0.0.1:8321\n")
        self.assertEqual(probe.call_args_list[0], mock.call("http://127.0.0.1:8321/api/ping", timeout=2))
        request = probe.call_args.args[0]
        self.assertEqual((request.full_url, request.get_header("Authorization")),
                         ("http://127.0.0.1:8321/api/link", f"Bearer {key.load(os.environ['PM_DB'])}"))
        opened.assert_called_once_with("http://127.0.0.1:8321/?code=abc")

    def test_already_running_uses_the_custom_port_everywhere(self):
        probe = _ping()
        with mock.patch("pm.cli.app.serve", side_effect=OSError), \
                mock.patch("pm.cli.app.urlopen", probe), \
                mock.patch("pm.cli.app.webbrowser.open") as opened:
            code, out = self.pm("ui", "--port", "9000")
        self.assertEqual(code, 0)
        self.assertIn("pm ui is already running: http://127.0.0.1:9000\n", out)
        self.assertEqual(probe.call_args_list[0], mock.call("http://127.0.0.1:9000/api/ping", timeout=2))
        opened.assert_called_once_with("http://127.0.0.1:9000/?code=abc")

    def test_without_a_browser_the_link_is_printed_for_a_person_but_never_into_a_log(self):
        for person in (True, False):
            with self.subTest(person=person), mock.patch("pm.cli.app.serve", side_effect=_serve), \
                    mock.patch("pm.cli.app.interactive", return_value=person):
                out = self.pm("ui", "--no-open")[1]
            self.assertEqual("?code=xyz" in out, person)

    def test_a_running_app_that_wont_let_us_in_is_explained(self):
        for code, words in ((401, "belongs to someone else"), (404, "older pm ui")):
            answer = mock.MagicMock()
            answer.__enter__.return_value.read.return_value = b'{"pm": true}'
            refused = HTTPError("http://x", code, "no", {}, None)
            with self.subTest(code=code), mock.patch("pm.cli.app.serve", side_effect=OSError), \
                    mock.patch("pm.cli.app.urlopen", side_effect=[answer, refused]), mock.patch("pm.cli.app.webbrowser.open"):
                self.assertIn(words, self.pm("ui")[1])

    def test_a_taken_port_that_is_not_pm_is_an_error(self):
        for probe in (_ping(b'{"other": true}'), mock.MagicMock(side_effect=OSError)):
            with self.subTest(probe=probe):
                with mock.patch("pm.cli.app.serve", side_effect=OSError), \
                        mock.patch("pm.cli.app.urlopen", probe), \
                        mock.patch("pm.cli.app.webbrowser.open"):
                    code, out = self.pm("ui")
                self.assertEqual(code, 1)
                self.assertTrue(out.endswith(
                    "error: port 8321 is in use; try pm ui --port 8322\n"))

    @mock.patch("sys.platform", "linux")
    def test_install_writes_the_ui_unit(self):
        config = Path(self.d.name) / "config"
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(config)}), \
                mock.patch("pm.service.shutil.which", return_value="/usr/bin/pm"), \
                mock.patch("pm.service._call", return_value=False):
            code, out = self.pm("ui", "--install")
        self.assertEqual(code, 0)
        text = (config / "systemd/user/pm-ui.service").read_text()
        self.assertIn("Description=pm ui: the local planner page", text)
        self.assertIn("ExecStart=/usr/bin/pm ui --no-open", text)
        self.assertTrue(out.endswith(
            "start it: systemctl --user daemon-reload && systemctl --user enable --now pm-ui\n"))


if __name__ == "__main__":
    unittest.main()
