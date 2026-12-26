"""pm setup: a few questions that take a new install to a working one. Every step can be skipped and run again."""
import getpass
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from pm import launcher, login, service, system, tools
from pm.db import DEFAULTS, get_setting, put_setting
from pm.llm import ask as llm_ask

PEAKS = {"1": "09-12", "morning": "09-12", "2": "13-16", "afternoon": "13-16", "3": "19-22", "evening": "19-22"}
CLAUDE_ARGS = '-p --tools "" --no-session-persistence --model haiku'
TEST_PROMPT = "Reply with just the word: ok"


class Stopped(Exception):
    """Ctrl-D or Ctrl-C: keep what is saved so far."""


class Setup:
    def __init__(self, conn, *, yes: bool = False, netrc_path: Path | None = None,
                 read: Callable[[str], str] = input, secret: Callable[[str], str] = getpass.getpass):
        self.conn, self.yes, self.netrc_path, self._read, self._secret = conn, yes, netrc_path, read, secret

    # --- asking ---

    def ask(self, question: str, default: str = "") -> str:
        """The answer, or default for an empty one (and always with --yes)."""
        if self.yes:
            return default
        try:
            return self._read(f"{question}{f' [{default}]' if default else ''}: ").strip() or default
        except (EOFError, KeyboardInterrupt):
            raise Stopped from None

    def confirm(self, question: str, default: bool) -> bool:
        if self.yes:
            return default
        while True:
            answer = self.ask(f"{question} [{'Y/n' if default else 'y/N'}]").lower()
            if answer in ("", "y", "yes", "n", "no"):
                return default if not answer else answer[0] == "y"
            print("  please answer y or n")

    def setting(self, key: str, question: str, read: Callable[[str], str] = str) -> None:
        """Ask until the answer is one put_setting takes."""
        while True:
            now = get_setting(self.conn, key, DEFAULTS[key])
            value = read(self.ask(question, now))
            if value == now:
                return
            try:
                put_setting(self.conn, key, value)
                return
            except ValueError as e:
                print(f"  {e}")

    # --- the steps ---

    def day(self) -> None:
        print("\n1. Your day")
        self.setting("hours_per_day", "Focused hours you really get in a day")
        self.setting("peak", "When are you sharpest? 1 morning, 2 afternoon, 3 evening, or hours like 10-13",
                     lambda answer: PEAKS.get(answer.lower(), answer))
        if self.yes:
            print(f"  {get_setting(self.conn, 'hours_per_day', DEFAULTS['hours_per_day'])} focused hours a day,"
                  f" sharpest {get_setting(self.conn, 'peak', DEFAULTS['peak'])}")

    def folders(self) -> None:
        print("\n2. Folders to search (your downloads, your notes)")
        separator = ";" if system.windows() else ":"

        def read(answer: str) -> str:
            return system.join_folders([part.strip().strip('"') for part in system.split_folders(answer)])
        self.setting("watch", f"Folders, separated by {separator}", read)
        if self.yes:
            print(f"  {get_setting(self.conn, 'watch', DEFAULTS['watch'])}")
        for part in system.split_folders(get_setting(self.conn, "watch", DEFAULTS["watch"])):
            if not Path(part).expanduser().is_dir():
                print(f"  note: {part} doesn't exist yet; pm picks it up once it does")

    def background(self) -> None:
        print("\n3. In the background")
        print("  The daemon indexes those folders and nudges you when a task should start.")
        for name, question in (("pm-watch", "Run it now and whenever you log in?"),
                               ("pm-ui", "Keep the app running too, so its page is always there?")):
            if service.installed(name):
                print(f"  {name}: already set to start at login")
                service.start(name)
            elif self.confirm(f"  {question}", True):
                try:
                    for line in service.install(name):
                        print(f"  {line}")
                except (ValueError, OSError) as e:
                    print(f"  couldn't set up {name}: {e}")
        if launcher.added() or self.confirm("  Put an icon for pm in your applications?", True):
            try:
                launcher.add()  # again too: it moves along when pm did
                print("  pm is in your applications menu")
            except ValueError as e:
                print(f"  {e}")

    def programs(self) -> None:
        print("\n4. PDFs")
        lacking = tools.missing(("pdftotext", "tesseract"))
        if not lacking:
            print("  the PDF and scan readers are installed")
            return
        commands = []
        for tool in lacking:
            command = tools.install_command(tool)
            print(f"  missing {tool.name}: {tool.use}" + (f"\n    {command}" if command else ""))
            if command:
                commands.append(command)
        name = tools.manager()
        if not commands or name not in ("brew", "winget") or shutil.which(name) is None:  # the others need sudo: yours to run
            print("  pm works without them; run the lines above whenever you like" if commands else
                  "  pm works without them; look for them in your system's package manager")
            return
        if not self.yes and self.confirm("  Install them now?", True):
            for command in commands:
                try:
                    ok = subprocess.run(system.program(system.split_command(command))).returncode == 0
                except OSError:
                    ok = False
                print("  installed" if ok else f"  that didn't work; try it yourself: {command}")
            if system.windows():
                print("  open a new terminal before using them, so Windows finds them")

    def models(self) -> list[tuple[str, str]]:
        """(name, llm_cmd) of the model programs on this machine."""
        found = []
        if exe := _find("claude"):
            found.append(("Claude Code (uses your Claude plan)", f"{_word(exe)} {CLAUDE_ARGS}"))
        if exe := _find("ollama"):
            found += [(f"Ollama, {name} (stays on this machine)", f"{_word(exe)} run {name}") for name in _ollama_models(exe)]
        if exe := _find("llm"):
            found.append(("llm, with its default model", _word(exe)))
        return found

    def model(self) -> None:
        print("\n5. A language model (optional)")
        print("  It writes spot-the-error cards and practice variants. Parts of your notes go to whatever you pick.")
        current = get_setting(self.conn, "llm_cmd", "")
        if self.yes:
            print(f"  {'using ' + current if current else 'skipped: pm setup asks, or see llm_cmd in the setup guide'}")
            return
        found = self.models()
        for n, (name, _) in enumerate(found, 1):
            print(f"  {n}) {name}")
        if not found:
            print("  found none of Claude Code, Ollama or llm; you can type any command that reads a prompt and prints a reply")
        while True:
            answer = self.ask("  A number, a command, or Enter to " + ("keep what you have" if current else "skip"))
            if not answer:
                return
            command = found[int(answer) - 1][1] if answer.isdecimal() and 1 <= int(answer) <= len(found) else answer
            if answer.isdecimal() and command == answer:
                print("  that number isn't in the list")
                continue
            try:
                put_setting(self.conn, "llm_cmd", command)
                print("  trying it…", flush=True)
                llm_ask(self.conn, TEST_PROMPT, timeout=90)
            except ValueError as e:
                put_setting(self.conn, "llm_cmd", current)
                print(f"  {e}")
                continue
            print("  it answers")
            return

    def site(self, key: str, scoreboard: bool) -> None:
        current = get_setting(self.conn, key, "")
        if self.yes:
            print(f"  {'using ' + current if current else 'skipped'}")
            return
        if current:
            print(f"  now: {current}")
        while True:
            url = self.ask("  Its address, or Enter to " + ("keep it" if current else "skip"))
            if not url:
                return
            url = (url if "://" in url else f"https://{url}").rstrip("/")
            try:
                put_setting(self.conn, key, url)
                self.login(url, scoreboard)
                return
            except ValueError as e:
                put_setting(self.conn, key, current)
                print(f"  {e}")

    def login(self, url: str, scoreboard: bool = False) -> None:
        """Ask for the site's login until the site takes it."""
        user = login.saved_user(url, self.netrc_path)
        if user is None or not self.confirm(f"  Use the saved login ({user})?", True):
            user = self.ask("  User name")
            try:
                password = self._secret("  Password (not shown): ")
            except (EOFError, KeyboardInterrupt):
                raise Stopped from None
            print(f"  saved in {login.save(url, user, password, self.netrc_path)}")
        login.check(url, self.netrc_path, scoreboard)
        print("  the site accepts it")

    def sites(self) -> None:
        print("\n6. Your notes site (optional): stats and a planner box on your phone")
        if not self.yes:
            print("  To make one first: https://github.com/Krishnasai2008/prod-max/tree/main/notes-site")
        self.site("notes_url", False)
        print("\n7. Versus (optional): a study scoreboard with friends")
        self.site("versus_url", True)

    def run(self) -> None:
        print("Setting up pm. Enter keeps the answer in [brackets]; Ctrl-C stops, and what you answered stays.")
        try:
            for step in (self.day, self.folders, self.background, self.programs, self.model, self.sites):
                step()
        except Stopped:
            print("\nstopped; pm setup picks it up again")
            return
        print("\nDone. Next:")
        print('  pm add "Maths problem set" --est 2h --due +3     your first task')
        print("  pm app                                           the app, in your browser")
        print("  pm doctor                                        what is set up, and how to fix what isn't")


def _word(path: str) -> str:
    return f'"{path}"' if any(ch.isspace() for ch in path) else path


def _find(name: str) -> str | None:
    """The program's full path, also where installers put it before a new terminal has the new PATH."""
    if found := system.which(name):
        return found
    suffix = ".exe" if system.windows() else ""
    path = Path.home() / ".local/bin" / f"{name}{suffix}"
    return str(path) if path.is_file() else None


def _ollama_models(exe: str) -> list[str]:
    try:
        out = subprocess.run([exe, "list"], capture_output=True, encoding="utf-8", errors="replace", timeout=10,
                             **system.QUIET)
    except (OSError, subprocess.SubprocessError):
        return []
    if out.returncode:
        return []
    names = [line.split()[0] for line in out.stdout.splitlines()[1:] if line.strip()]
    return [name for name in names if "embed" not in name][:5]


def interactive() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()
