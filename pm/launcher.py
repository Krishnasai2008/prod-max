"""pm among your other apps: an icon in the applications menu that starts the app when it isn't running, and opens it."""
import os
import plistlib
import shlex
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from pm import client, service, system
from pm.client import PORT

UI = Path(__file__).parent / "ui"
_LNK = ("$ErrorActionPreference = 'Stop'; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:PM_LNK); "
        "$s.TargetPath = $env:PM_TARGET; $s.Arguments = $env:PM_ARGS; $s.IconLocation = $env:PM_ICON; "
        "$s.WorkingDirectory = $env:USERPROFILE; $s.Description = 'What to work on today'; $s.Save()")


def start(port: int) -> str:
    """The app's address, started first when nothing answers there."""
    url = f"http://127.0.0.1:{port}"
    if client.ping(url):
        return url
    if not (service.installed("pm-ui") and service.start("pm-ui") and client.wait(url, 5)):
        system.background([sys.executable, "-I", "-m", "pm", "ui", "--no-open", "--port", str(port)])
    if not client.wait(url):
        raise ValueError(f"the app didn't start: pm ui --port {port} in a terminal says why")
    return url


def stop(port: int) -> bool:
    """Stop the app that answers there, however it was started; False when none does."""
    url = f"http://127.0.0.1:{port}"
    if not client.ping(url):
        return False
    if port == PORT and service.installed("pm-ui") and service.stop("pm-ui") and client.gone(url, 5):
        return True  # asked to quit instead, it would be started again
    client.post(url, "/api/quit", {})
    if not client.gone(url):
        raise ValueError(f"the app on {url} is still running")
    return True


# --- the icon --------------------------------------------------------------------------------------

def _icns(png: bytes) -> bytes:
    """A macOS icon file around a 512 px PNG."""
    return b"icns" + struct.pack(">I", 16 + len(png)) + b"ic09" + struct.pack(">I", 8 + len(png)) + png


def _ico(png: bytes) -> bytes:
    """A Windows icon file around a 256 px PNG."""
    return struct.pack("<HHH", 0, 1, 1) + struct.pack("<BBBBHHII", 0, 0, 0, 0, 1, 32, len(png), 22) + png


def _data() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share")


def places() -> list[Path]:
    """What add makes, and remove takes away; the first one is the icon people see."""
    if system.windows():
        return [Path(os.environ.get("APPDATA") or Path.home() / "AppData/Roaming") / "Microsoft/Windows/Start Menu/Programs/pm.lnk",
                system.data_dir() / "pm.ico"]
    if system.mac():
        return [Path.home() / "Applications/pm.app"]
    return [_data() / "applications/prod-max.desktop", _data() / "icons/hicolor/scalable/apps/prod-max.svg"]


def added() -> bool:
    return places()[0].exists()


def _add_linux(entry: Path, icon: Path) -> None:
    pm = service._pm()
    for path in (entry, icon):
        path.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(UI / "icon.svg", icon)
    # the desktop entry format: quoted, with a backslash before " ` $ and \, which the file itself doubles, and % doubled
    quoted = "".join("\\" + ch if ch in '"`$\\' else ch for ch in pm).replace("\\", "\\\\").replace("%", "%%")
    entry.write_text(f'[Desktop Entry]\nType=Application\nName=pm\nComment=What to work on today\nExec="{quoted}" app\n'
                     "Icon=prod-max\nTerminal=false\nCategories=Office;Calendar;Education;\nKeywords=planner;tasks;study;\n", encoding="utf-8")


def _add_mac(app: Path) -> None:
    pm = service._pm()
    shutil.rmtree(app, ignore_errors=True)
    for name in ("MacOS", "Resources"):
        (app / "Contents" / name).mkdir(parents=True)
    (app / "Contents/Resources/pm.icns").write_bytes(_icns((UI / "icon-512.png").read_bytes()))
    with open(app / "Contents/Info.plist", "wb") as f:
        plistlib.dump({"CFBundleName": "pm", "CFBundleIdentifier": "dev.prod-max.app", "CFBundleExecutable": "pm", "CFBundleIconFile": "pm",
                       "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1", "LSUIElement": True}, f)
    script = app / "Contents/MacOS/pm"
    # an app starts with a bare PATH: keep this one, so Homebrew's programs are found
    script.write_text(f"#!/bin/sh\nexport PATH={shlex.quote(os.environ.get('PATH', ''))}\nexec {shlex.quote(pm)} app\n", encoding="utf-8")
    script.chmod(0o755)


def _add_windows(link: Path, icon: Path) -> None:
    shell = shutil.which("powershell") or shutil.which("pwsh")
    if shell is None:
        raise ValueError("Windows PowerShell is needed to make the icon")
    for path in (link, icon):
        path.parent.mkdir(parents=True, exist_ok=True)
    icon.write_bytes(_ico((UI / "icon-256.png").read_bytes()))
    exe = Path(sys.executable).with_name("pythonw.exe")
    env = {**os.environ, "PM_LNK": str(link), "PM_TARGET": str(exe if exe.is_file() else sys.executable), "PM_ARGS": "-I -m pm app", "PM_ICON": str(icon)}
    try:
        done = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", _LNK], env=env, capture_output=True, timeout=60, **system.QUIET)
    except (OSError, subprocess.SubprocessError) as e:
        raise ValueError(f"couldn't make the icon: {e}") from None
    if done.returncode or not link.is_file():
        raise ValueError(f"couldn't make the icon: {done.stderr.decode(errors='replace').strip()[:200]}")


def add() -> Path:
    where = places()
    try:
        (_add_windows if system.windows() else _add_mac if system.mac() else _add_linux)(*where)
    except OSError as e:
        raise ValueError(f"couldn't make the icon: {e}") from None
    return where[0]


def remove() -> bool:
    found = added()
    for path in places():
        shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
    return found
