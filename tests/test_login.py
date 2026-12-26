import netrc
import os
import tempfile
import unittest
from pathlib import Path

from pm import login

URL = "https://x.pages.dev"


class TestSave(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.path = Path(self.d.name) / ".netrc"

    def read(self, host="x.pages.dev"):
        found = netrc.netrc(self.path).hosts.get(host)
        return found and (found[0], found[2])

    def test_a_new_file_is_private(self):
        login.save(URL, "ana", "pw", self.path)
        self.assertEqual(self.path.read_text(), "machine x.pages.dev login ana password pw\n")
        if os.name != "nt":
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(login.saved_user(URL, self.path), "ana")
        self.assertEqual([p.name for p in Path(self.d.name).iterdir()], [".netrc"])

    def test_odd_passwords_come_back_as_typed(self):
        for password in ("a b", 'q"uote', "back\\slash", "#hash", "é→", "machine y login z", "default", "'", "%x%", "\\"):
            with self.subTest(password=password):
                login.save(URL, "ana díaz", password, self.path)
                self.assertEqual(self.read(), ("ana díaz", password))
        self.assertEqual(self.path.read_text(encoding="utf-8").count("machine x.pages.dev"), 1)

    def test_everything_else_in_the_file_stays(self):
        self.path.write_text("# mine\nmachine a.com\n  login me\n  password \"p q\"\nmachine x.pages.dev login old password old"
                             "\nmacdef init\ncd /machine x.pages.dev\n\nmachine b.com login u account ac password p\n"
                             "default login anonymous password me@\n")
        login.save(URL, "new", "pw", self.path)
        text = self.path.read_text()
        self.assertEqual(self.read(), ("new", "pw"))
        self.assertEqual((self.read("a.com"), self.read("b.com")), (("me", "p q"), ("u", "p")))
        self.assertIn("# mine\n", text)
        self.assertIn("macdef init\ncd /machine x.pages.dev\n\n", text)
        self.assertNotIn("old", text)
        self.assertLess(text.index("machine x.pages.dev login new"), text.index("default login"))

    def test_a_file_without_a_last_newline(self):
        self.path.write_text("machine a.com login me password p")
        login.save(URL, "u", "pw", self.path)
        self.assertEqual((self.read("a.com"), self.read()), (("me", "p"), ("u", "pw")))

    def test_a_broken_file_is_left_alone(self):
        self.path.write_text("machine a.com login me password p\nnonsense here\n")
        with self.assertRaisesRegex(ValueError, "can't read"):
            login.save(URL, "u", "pw", self.path)
        self.assertEqual(self.path.read_text(), "machine a.com login me password p\nnonsense here\n")
        self.assertEqual(len(list(Path(self.d.name).iterdir())), 1)

    def test_bad_logins_and_addresses(self):
        for user, password in (("", "p"), ("u", ""), ("u\nmachine z", "p"), ("u", "a\x00b"), ("a:b", "p")):
            with self.subTest(user=user), self.assertRaises(ValueError):
                login.save(URL, user, password, self.path)
        for url in ("http://x.dev", "x.dev", "https://", ""):
            with self.subTest(url=url), self.assertRaises(ValueError):
                login.save(url, "u", "p", self.path)
        self.assertFalse(self.path.exists())

    def test_a_symlinked_file_stays_a_symlink(self):
        real = Path(self.d.name) / "dotfiles-netrc"
        real.touch()
        try:
            self.path.symlink_to(real)
        except OSError:
            self.skipTest("needs symlinks")
        login.save(URL, "u", "p", self.path)
        self.assertTrue(self.path.is_symlink())
        self.assertIn("x.pages.dev", real.read_text())
