import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from pm import db, files, system
from pm.evidence import short_label
from pm.llm import _run

windows = mock.patch("sys.platform", "win32")
linux = mock.patch("sys.platform", "linux")


class TestFolders(unittest.TestCase):
    @windows
    def test_windows_folders(self):
        for value, parts in [
            (r"C:\Users\Ana Díaz\Downloads", [r"C:\Users\Ana Díaz\Downloads"]),
            (r"C:\a;D:\b c", [r"C:\a", r"D:\b c"]),
            (r"C:\a:D:/b", [r"C:\a", "D:/b"]),  # the Linux separator, as the guides once said
            (r"~/Downloads:~/uni", ["~/Downloads", "~/uni"]),
            (r"\\nas\share;~\OneDrive\Uni", [r"\\nas\share", r"~\OneDrive\Uni"]),
            (" ; ", []), ("", []),
        ]:
            with self.subTest(value=value):
                self.assertEqual(system.split_folders(value), parts)
                self.assertEqual(system.split_folders(system.join_folders(parts)), parts)

    @linux
    def test_unix_folders_keep_semicolons(self):
        self.assertEqual(system.split_folders("/a;b:~/c"), ["/a;b", "~/c"])

    @windows
    def test_windows_full_paths(self):
        for good in (r"C:\x", "d:/x", "~/x", "~\\x", r"\\nas\share\x"):
            self.assertTrue(system.full_path(good), good)
        for bad in ("Downloads", r"..\x", "C:x", r"\x", "~x", ""):
            self.assertFalse(system.full_path(bad), bad)

    def test_a_windows_watch_setting_is_accepted_and_checked(self):
        conn = db.connect(":memory:")
        self.addCleanup(conn.close)
        with windows:
            db.put_setting(conn, "watch", r"C:\Users\me\Downloads;D:\Uni notes")
            self.assertEqual(len(files.roots(conn)), 2)
            with self.assertRaises(ValueError):
                db.put_setting(conn, "watch", r"C:\ok;Downloads")
        with linux, self.assertRaises(ValueError):
            db.put_setting(conn, "watch", r"C:\Users\me\Downloads")

    @windows
    def test_the_database_folder(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": r"C:\Users\me\AppData\Local"}):
            self.assertEqual(system.data_dir(), Path(r"C:\Users\me\AppData\Local") / "prod-max")

    def test_labels_lose_their_folder_on_every_system(self):
        for label, short in [("/home/me/os/n.md#TLB", "n.md#TLB"), (r"C:\Users\me\n.md#TLB", "n.md#TLB"),
                             ("D:/uni/n.md", "n.md"), (r"\\nas\uni\n.md#A", "n.md#A"), ("~/n.md#x", "n.md#x"),
                             (r"~\uni\n.md", "n.md"), (r"/home/me/odd\name.md", r"odd\name.md"),
                             ("What is a TLB?", "What is a TLB?"), ("A: or B:?", "A: or B:?")]:
            with self.subTest(label=label):
                self.assertEqual(short_label(label), short)


class TestCommands(unittest.TestCase):
    @windows
    def test_windows_command_lines(self):
        for line, words in [
            (r"C:\Users\me\.local\bin\claude.exe -p --tools \"\"".replace('\\"', '"'),
             [r"C:\Users\me\.local\bin\claude.exe", "-p", "--tools", ""]),
            (r'"C:\Program Files\Ollama\ollama.exe" run qwen2.5:7b', [r"C:\Program Files\Ollama\ollama.exe", "run", "qwen2.5:7b"]),
            (r"C:\Users\O'Brien\llm.exe -m x", [r"C:\Users\O'Brien\llm.exe", "-m", "x"]),
            ("x # not a comment", ["x", "#", "not", "a", "comment"]),
        ]:
            with self.subTest(line=line):
                self.assertEqual(system.split_command(line), words)
        with self.assertRaises(ValueError):
            system.split_command('"unclosed')

    @linux
    def test_unix_command_lines_are_unchanged(self):
        self.assertEqual(system.split_command(r"a 'b c' d\ e"), ["a", "b c", "d e"])

    def test_programs_are_spelled_out_on_windows_only(self):
        with mock.patch("pm.system.shutil.which", return_value=r"C:\npm\claude.CMD"):
            with windows:
                self.assertEqual(system.program(["claude", "-p"]), [r"C:\npm\claude.CMD", "-p"])
            with linux:
                self.assertEqual(system.program(["claude", "-p"]), ["claude", "-p"])
        with windows, mock.patch("pm.system.shutil.which", return_value=None):
            self.assertEqual(system.program(["nope"]), ["nope"])
            self.assertEqual(system.program([]), [])

    def test_tesseract_is_found_where_its_installer_puts_it(self):
        with tempfile.TemporaryDirectory() as d, windows, mock.patch("pm.system.shutil.which", return_value=None), \
                mock.patch.dict(os.environ, {"ProgramFiles": d}):
            self.assertIsNone(system.which("tesseract"))
            exe = Path(d) / "Tesseract-OCR/tesseract.exe"
            exe.parent.mkdir()
            exe.touch()
            self.assertEqual(system.which("tesseract"), str(exe))
            self.assertIsNone(system.which("pdftotext"))

    def test_quote(self):
        with windows:
            self.assertEqual(system.quote("paging"), "paging")
            self.assertEqual(system.quote("virtual memory"), '"virtual memory"')
        with linux:
            self.assertEqual(system.quote("it's"), "'it'\"'\"'s'")

    def test_a_timeout_ends_the_command_and_its_children(self):
        with tempfile.TemporaryDirectory() as d:
            mark = Path(d) / "mark"
            child = f"import time; time.sleep(4); open({str(mark)!r}, 'w').close()"
            parent = f"import subprocess, sys; subprocess.run([sys.executable, '-c', {child!r}])"
            begun = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                _run([sys.executable, "-c", parent], input="", timeout=1.5)
            self.assertLess(time.monotonic() - begun, 10)
            time.sleep(4)
            self.assertFalse(mark.exists(), "the grandchild kept running")

    def test_prompts_and_replies_are_utf8(self):
        echo = "import sys; sys.stdout.buffer.write(sys.stdin.buffer.read())"
        self.assertEqual(_run([sys.executable, "-c", echo], input="naïve → ∑ 日本", timeout=30).stdout, "naïve → ∑ 日本")

    def test_a_windows_crash_reads_like_a_unix_one(self):
        with windows:
            self.assertEqual(system.crash_code(0xC0000005), 139)
            self.assertEqual(system.crash_code(0xC0000005 - 2**32), 139)
            self.assertEqual(system.crash_code(2), 2)
        with linux:
            self.assertEqual(system.crash_code(-11), -11)


class TestDesktop(unittest.TestCase):
    @windows
    def test_a_windows_notification_never_puts_the_message_in_the_script(self):
        message = '"; Remove-Item C:\\ -Recurse #'
        with mock.patch("pm.system.shutil.which", return_value="powershell.exe"):
            argv, env = system.notify_command(message)
        self.assertFalse(any("Remove-Item" in part for part in argv))
        self.assertEqual(env, {"PM_NUDGE": message})

    @windows
    def test_windows_opens_with_startfile(self):
        with mock.patch("os.startfile", create=True) as opened:
            system.open_target(r"C:\x y.pdf")
        opened.assert_called_once_with(r"C:\x y.pdf")
        with mock.patch("os.startfile", create=True, side_effect=OSError(1155, "No application")), \
                self.assertRaisesRegex(ValueError, "couldn't open"):
            system.open_target("x")

    def test_the_clipboard_tool_per_system(self):
        with mock.patch("pm.system.shutil.which", side_effect=lambda name: f"/bin/{name}"):
            for platform, tool in (("win32", "clip"), ("darwin", "pbcopy"), ("linux", "wl-copy")):
                with mock.patch("sys.platform", platform):
                    self.assertEqual(system.copy_command(), [f"/bin/{tool}"])
        with windows, mock.patch("pm.system.shutil.which", return_value="clip.exe"), \
                mock.patch("pm.system.subprocess.run") as run:
            self.assertTrue(system.copy("é"))
        self.assertEqual(run.call_args.kwargs["input"].decode("utf-16"), "é")


class TestOutput(unittest.TestCase):
    def test_a_symbol_the_code_page_lacks_does_not_end_the_command(self):
        for platform in ("win32", "linux"):
            stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
            with mock.patch("sys.platform", platform), mock.patch("sys.stdout", stream):
                system.utf8_output()
                print("▶ é", flush=True)
            self.assertIn("▶ é".encode() if platform == "win32" else b"? \xe9", stream.buffer.getvalue())

    def test_without_a_console_output_goes_to_a_log(self):
        with tempfile.TemporaryDirectory() as d, mock.patch("pm.system.data_dir", return_value=Path(d)), \
                mock.patch("sys.stdout", None), mock.patch("sys.stderr", None):
            system.log_output("pm-watch")
            print("indexed 1 ▶")
            sys.stdout.close()
            self.assertEqual((Path(d) / "logs/pm-watch.log").read_text(encoding="utf-8"), "indexed 1 ▶\n")

    def test_a_console_is_left_alone(self):
        with mock.patch("pm.system.data_dir") as data_dir:
            system.log_output("pm-watch")
        data_dir.assert_not_called()


class TestWindowsFiles(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.TemporaryDirectory()
        self.addCleanup(self.d.cleanup)
        self.c = db.connect(":memory:")
        self.addCleanup(self.c.close)
        db.set_setting(self.c, "watch", self.d.name)

    def add(self, name, text="paging"):
        path = Path(self.d.name) / name
        path.write_text(text, encoding="utf-8")
        os.utime(path, (1700000000, 1700000000))
        return path

    def test_system_and_lock_files_are_not_indexed(self):
        from datetime import datetime
        for name in ("desktop.ini", "Thumbs.db", "~$essay.docx", "essay.txt"):
            self.add(name)
        self.assertEqual(files.scan(self.c, datetime(2026, 11, 9)).added, 1)

    def test_a_cloud_only_file_is_indexed_by_name_and_read_once_it_is_here(self):
        from datetime import datetime
        self.add("lecture.txt", "belady")
        read = []

        def extract(path):
            read.append(path.name)
            return path.read_text(encoding="utf-8")
        with mock.patch("pm.files._online_only", return_value=True):
            files.scan(self.c, datetime(2026, 11, 9), extract)
            self.assertEqual((read, len(files.find(self.c, "lecture"))), ([], 1))
            self.assertEqual(files.scan(self.c, datetime(2026, 11, 9), extract).updated, 0)
        self.assertEqual(files.scan(self.c, datetime(2026, 11, 9), extract).updated, 1)
        self.assertEqual((read, len(files.find(self.c, "belady"))), (["lecture.txt"], 1))

    def test_a_byte_order_mark_does_not_hide_the_first_heading(self):
        from pm.excerpt import excerpt, outline
        path = Path(self.d.name) / "n.md"
        path.write_bytes(b"\xef\xbb\xbf# TLB\r\na\r\nb\r\nc\r\n")
        self.assertEqual([s.title for s in outline(path)], ["TLB"])
        self.assertIn("a", excerpt(path, "TLB"))
