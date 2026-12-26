import io
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from pm import tools
from pm.db import connect, get_setting, put_setting
from pm.setup import Setup
from tests.helpers import CliCase

ECHO = f'"{sys.executable}" -c "print(1)"'


class TestSetup(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.c = connect(":memory:")
        self.addCleanup(self.c.close)
        for patch in (mock.patch("pm.service.installed", return_value=False),
                      mock.patch("pm.service.install", side_effect=lambda name: [f"started {name}"]),
                      mock.patch("pm.launcher.added", return_value=False),
                      mock.patch("pm.launcher.add"),
                      mock.patch("pm.setup.tools.missing", return_value=[]),
                      mock.patch("pm.setup._find", return_value=None)):
            setattr(self, patch.attribute, patch.start())
            self.addCleanup(patch.stop)

    def run_setup(self, *answers, yes=False, secrets=(), only=None):
        """Answers in order; running out is Ctrl-D."""
        left, hidden = list(answers), list(secrets)
        out = io.StringIO()

        def read(question):
            out.write(question + "\n")
            if not left:
                raise EOFError
            return left.pop(0)
        setup = Setup(self.c, yes=yes, netrc_path=Path(self.d.name) / "netrc", read=read, secret=lambda q: hidden.pop(0))
        with redirect_stdout(out):
            getattr(setup, only)() if only else setup.run()
        self.assertEqual(left, [], "not every answer was asked for")
        return out.getvalue()

    def value(self, key):
        return get_setting(self.c, key, "")

    def test_enter_all_the_way_through_changes_nothing(self):
        out = self.run_setup("", "", "", "n", "n", "n", "", "", "")
        self.assertIn("Done. Next:", out)
        self.add.assert_not_called()
        self.assertEqual(self.c.execute("SELECT count(*) FROM settings").fetchone()[0], 0)
        self.install.assert_not_called()

    def test_yes_asks_nothing_and_starts_the_background(self):
        self.assertIn("Done. Next:", self.run_setup(yes=True))
        self.assertEqual([c.args[0] for c in self.install.call_args_list], ["pm-watch", "pm-ui"])
        self.add.assert_called_once_with()

    def test_yes_keeps_what_was_set(self):
        put_setting(self.c, "hours_per_day", "6")
        put_setting(self.c, "llm_cmd", "my-llm")
        self.run_setup(yes=True)
        self.assertEqual((self.value("hours_per_day"), self.value("llm_cmd")), ("6", "my-llm"))

    def test_a_bad_answer_is_asked_again(self):
        out = self.run_setup("lots", "5", "3", only="day")
        self.assertIn("hours_per_day must be between 0.1 and 16", out)
        self.assertEqual((self.value("hours_per_day"), self.value("peak")), ("5", "19-22"))

    def test_stopping_keeps_the_answers_so_far(self):
        self.assertIn("pm setup picks it up again", self.run_setup("5"))
        self.assertEqual(self.value("hours_per_day"), "5")

    def test_a_missing_folder_is_only_a_note(self):
        gone = str(Path(self.d.name) / "gone")
        self.assertIn("doesn't exist yet", self.run_setup(gone, only="folders"))
        self.assertEqual(self.value("watch"), gone)

    def test_a_service_that_fails_does_not_stop_the_setup(self):
        self.install.side_effect = ValueError("install pm first")
        self.assertIn("couldn't set up pm-watch: install pm first", self.run_setup("y", "n", "n", only="background"))

    def test_an_icon_that_fails_does_not_stop_the_setup(self):
        self.add.side_effect = ValueError("no room")
        self.assertIn("no room", self.run_setup("n", "n", "y", only="background"))

    def test_a_model_is_tried_before_it_is_kept(self):
        out = self.run_setup("no-such-program-xyz", ECHO, only="model")
        self.assertIn("not found", out)
        self.assertIn("it answers", out)
        self.assertEqual(self.value("llm_cmd"), ECHO)

    def test_a_model_that_fails_leaves_the_old_one(self):
        put_setting(self.c, "llm_cmd", "old")
        self.run_setup("no-such-program-xyz", "", only="model")
        self.assertEqual(self.value("llm_cmd"), "old")

    def test_found_models_are_offered_by_number(self):
        self._find.side_effect = lambda name: "/opt/my apps/claude" if name == "claude" else None
        with mock.patch("pm.setup.llm_ask", return_value="ok") as ask:
            out = self.run_setup("7", "1", only="model")
        self.assertIn("1) Claude Code", out)
        self.assertIn("that number isn't in the list", out)
        self.assertTrue(self.value("llm_cmd").startswith('"/opt/my apps/claude" -p --tools ""'))
        ask.assert_called_once()

    def test_a_site_is_kept_only_once_its_login_works(self):
        with mock.patch("pm.login.check", side_effect=[ValueError("login failed: HTTP 401"), None]):
            out = self.run_setup("x.pages.dev", "ana", "x.pages.dev/", "n", "ana", "", secrets=("bad", "good"), only="sites")
        self.assertIn("HTTP 401", out)
        self.assertIn("the site accepts it", out)
        self.assertNotIn("good", out)
        self.assertEqual((self.value("notes_url"), self.value("versus_url")), ("https://x.pages.dev", ""))

    def test_a_site_that_never_works_is_not_saved(self):
        with mock.patch("pm.login.check", side_effect=ValueError("login failed: no route")):
            self.run_setup("https://x.dev", "u", "", "", secrets=("p",), only="sites")
        self.assertEqual(self.value("notes_url"), "")


class TestTools(unittest.TestCase):
    def test_every_system_has_a_command_for_the_pdf_tools(self):
        for platform, manager, start in (("linux", "apt", "sudo apt install "), ("linux", "pacman", "sudo pacman -S "),
                                         ("darwin", "brew", "brew install "), ("win32", "winget", "winget install ")):
            with self.subTest(manager=manager), mock.patch("sys.platform", platform), \
                    mock.patch("pm.tools.shutil.which", side_effect=lambda n: "/x" if n == manager else None):
                for tool in tools.tools()[:4]:
                    self.assertTrue(tools.install_command(tool).startswith(start))

    def test_an_unknown_linux_gets_no_command(self):
        with mock.patch("sys.platform", "linux"), mock.patch("pm.tools.shutil.which", return_value=None):
            self.assertIsNone(tools.install_command(tools.tools()[0]))


class TestCommands(CliCase):
    def test_version(self):
        with self.assertRaises(SystemExit) as caught:
            self.pm("--version")
        self.assertEqual(caught.exception.code, 0)

    def test_setup_without_a_terminal_says_what_to_do(self):
        code, out = self.pm("setup", stdin="")
        self.assertEqual(code, 1)
        self.assertIn("pm setup --yes", out)

    def test_login_needs_an_address(self):
        self.assertEqual(self.pm("login")[0], 1)
        self.assertEqual(self.pm("login", "http://x.dev")[0], 1)

    def test_a_new_user_is_told_where_to_start(self):
        self.assertIn("pm setup", self.pm("today")[1])
        self.pm("add", "x", "--est", "1h")
        self.assertNotIn("pm setup", self.pm("today")[1])


if __name__ == "__main__":
    unittest.main()
