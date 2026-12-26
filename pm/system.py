"""Everything that differs between Linux, macOS and Windows, in one place.

The rest of pm asks here how to split a list of folders, find a program, open a file, show a notification or stop a
command. Checks read sys.platform when called, so the tests can stand in for another system.
"""
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
from pathlib import Path, PureWindowsPath

# A console program started by the windowless daemon would flash a window of its own on Windows.
QUIET: dict = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}

_TOAST = """
$ErrorActionPreference = 'Stop'
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime]
$xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent(
    [Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$text = $xml.GetElementsByTagName('text')
[void]$text.Item(0).AppendChild($xml.CreateTextNode('pm'))
[void]$text.Item(1).AppendChild($xml.CreateTextNode($env:PM_NUDGE))
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier(
    '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe'
).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""

# Installers that don't put the program on PATH, looked in after PATH itself.
_WINDOWS_PLACES = {"tesseract": ("Tesseract-OCR",), "git": ("Git/cmd",), "node": ("nodejs",)}


def windows() -> bool:
    return sys.platform == "win32"


def mac() -> bool:
    return sys.platform == "darwin"


def data_dir() -> Path:
    if windows():
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData/Local") / "prod-max"
    return Path.home() / ".local/share/prod-max"


def split_folders(value: str) -> list[str]:
    """The folders of a watch setting. ':' separates them; on Windows ';' does, or a ':' that isn't a drive's."""
    parts = re.split(r";|:(?![\\/])", value) if windows() else value.split(":")
    return [part for part in parts if part.strip()]


def join_folders(folders: list[str]) -> str:
    return (";" if windows() else ":").join(folders)


def full_path(text: str) -> bool:
    """Whether a typed path says where it is by itself: /x, ~/x, and on Windows C:\\x, ~\\x and \\\\server\\share too."""
    if text.startswith("~/"):
        return True
    if windows():
        return text.startswith("~\\") or PureWindowsPath(text).is_absolute()
    return text.startswith("/")


def short(path: str | Path) -> str:
    """The path as people write it: ~ for the home folder."""
    path, home = Path(path), Path.home()
    if path == home:
        return "~"
    try:
        return f"~{os.sep}{path.relative_to(home)}"
    except ValueError:
        return str(path)


def split_command(value: str) -> list[str]:
    """A command line's words. On Windows a backslash is part of a path and only double quotes quote."""
    if not windows():
        return shlex.split(value)
    lexer = shlex.shlex(value, posix=True, punctuation_chars=False)
    lexer.whitespace_split = True
    lexer.commenters = lexer.escape = ""
    lexer.quotes = '"'
    return list(lexer)


def quote(text: str) -> str:
    """text as one word to paste into a terminal."""
    if not windows():
        return shlex.quote(text)
    return text if re.fullmatch(r"[\w.:\\/~-]+", text) else '"' + text.replace('"', '""') + '"'


def which(name: str) -> str | None:
    """shutil.which, plus the places Windows installers use without touching PATH."""
    found = shutil.which(name)
    if found or not windows():
        return found
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 os.environ.get("LOCALAPPDATA") and os.path.join(os.environ["LOCALAPPDATA"], "Programs")):
        for place in _WINDOWS_PLACES.get(name, ()) if base else ():
            path = Path(base) / place / f"{name}.exe"
            if path.is_file():
                return str(path)
    return None


def program(argv: list[str]) -> list[str]:
    """argv with its program spelled out on Windows, where npm's `claude` is really claude.cmd and Popen can't tell."""
    found = which(argv[0]) if windows() and argv else None
    return [found, *argv[1:]] if found else argv


def own_group() -> dict:
    """Popen options that let stop_group end the command and everything it started."""
    if os.name == "nt":
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def background(argv: list[str]) -> subprocess.Popen:
    """Start one of pm's own programs that goes on after this one ends, without a window."""
    exe = Path(argv[0])
    if windows() and exe.with_name("pythonw.exe").is_file():
        argv = [str(exe.with_name("pythonw.exe")), *argv[1:]]
    apart = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
             else {"start_new_session": True})
    return subprocess.Popen(argv, cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **apart)


def stop_group(proc: subprocess.Popen) -> None:
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=15, **QUIET)
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass  # already gone
    try:
        proc.kill()  # taskkill can be missing or refused; the command itself still goes
    except OSError:
        pass


def open_target(target: str) -> None:
    """Open a file, folder or address in its usual program."""
    if windows():
        try:
            os.startfile(target)
        except OSError as e:
            raise ValueError(f"couldn't open {target}: {e.strerror or e}") from None
        return
    name = "open" if mac() else "xdg-open"
    exe = shutil.which(name)
    if exe is None:
        raise ValueError(f"{name} is not installed")
    try:
        subprocess.Popen([exe, target], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    except (OSError, RuntimeError) as e:
        raise ValueError(f"couldn't start {name}: {e}") from None


def notify_command(message: str) -> tuple[list[str], dict[str, str]] | None:
    """(argv, extra environment) that shows a notification, or None. The message is never part of a script."""
    if windows():
        exe = shutil.which("powershell")  # Windows PowerShell: the newer pwsh can't reach the toast classes
        return ([exe, "-NoProfile", "-NonInteractive", "-Command", _TOAST], {"PM_NUDGE": message}) if exe else None
    if mac():
        exe = shutil.which("osascript")
        return ([exe, "-e", "on run argv", "-e", 'display notification (item 1 of argv) with title "pm"',
                 "-e", "end run", message], {}) if exe else None
    exe = shutil.which("notify-send")
    return ([exe, "-a", "pm", "pm", message], {}) if exe else None


def notify(message: str) -> bool:
    found = notify_command(message)
    if found is None:
        return False
    argv, extra = found
    try:
        return subprocess.run(argv, env={**os.environ, **extra}, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=30, **QUIET).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def copy_command() -> list[str] | None:
    names = ((["clip"],) if windows() else (["pbcopy"],) if mac()
             else (["wl-copy"], ["xclip", "-selection", "clipboard"], ["clip.exe"]))  # clip.exe: WSL
    return next(([exe, *argv[1:]] for argv in names if (exe := shutil.which(argv[0]))), None)


def copy(text: str) -> bool:
    """Put text on the clipboard; False when there is no tool for it."""
    argv = copy_command()
    if argv is None:
        return False
    # clip.exe reads its input in the old code page unless it starts as UTF-16
    data = text.encode("utf-16") if Path(argv[0]).stem.lower() == "clip" else text.encode()
    try:
        subprocess.run(argv, input=data, check=True, timeout=10, **QUIET)
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"couldn't copy: {e}") from None
    return True


# Windows reports a crash as an NTSTATUS; bug tags know the Unix codes.
_CRASHES = {0xC0000005: 139, 0xC00000FD: 139, 0xC0000094: 136, 0xC0000374: 134, 0xC0000409: 134}


def crash_code(code: int) -> int:
    return _CRASHES.get(code & 0xFFFFFFFF, code) if windows() else code


def utf8_output() -> None:
    """Never let a ▶ or an é end a command: a redirected Windows stream has the old code page, which lacks them."""
    for stream in (sys.stdout, sys.stderr):
        if not hasattr(stream, "reconfigure"):
            continue
        try:
            if windows() and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="replace")
            else:
                stream.reconfigure(errors="replace")
        except (OSError, ValueError):
            pass


def log_output(name: str) -> None:
    """pythonw has no console and no stdout: keep what the daemon and the app would print in a file."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    path = data_dir() / "logs" / f"{name}.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.exists() and path.stat().st_size > 1_000_000
        stream = open(path, "w" if fresh else "a", encoding="utf-8", errors="replace", buffering=1)
    except OSError:
        stream = open(os.devnull, "w")
    sys.stdout = sys.stdout or stream
    sys.stderr = sys.stderr or stream
