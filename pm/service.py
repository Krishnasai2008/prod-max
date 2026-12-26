"""The background daemon and the always-on app: start at login, start now, stop, remove.

Linux uses systemd user units, macOS launch agents. Windows uses the user's own Run key, which needs no administrator
(a logon task in Task Scheduler does), and pythonw, which has no console window.
"""
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

from pm import system
from pm.system import QUIET

UNITS = {"pm-watch": ("pm watch: index folders, nudge, push stats", "watch"),
         "pm-ui": ("pm ui: the local planner page", "ui --no-open")}
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_STOP = ("Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe'\" | Where-Object { $_.CommandLine -and "
         "$_.CommandLine.Contains($env:PM_MATCH) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force "
         "-ErrorAction SilentlyContinue }")


def _call(argv: list[str], env: dict | None = None) -> bool:
    try:
        return subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=60, env=env, **QUIET).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _systemd_file(name: str) -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / f"systemd/user/{name}.service"


def _agent_file(name: str) -> Path:
    return Path.home() / f"Library/LaunchAgents/dev.prod-max.{name}.plist"


def _pm() -> str:
    if pm := shutil.which("pm"):
        return pm
    for path in (Path.home() / ".local/bin/pm", Path(sys.executable).with_name("pm")):  # a terminal from before the install
        if path.is_file():
            return str(path)
    raise ValueError("can't find the pm program: open a new terminal and try again")


# --- Windows ---------------------------------------------------------------------------------------

def _tail(name: str) -> str:
    return f"-I -m pm {UNITS[name][1]}"  # -I: a pm.py in whatever folder Windows starts us in is not imported


def windows_command(name: str, python: str | None = None) -> str:
    exe = Path(python or sys.executable)
    windowless = exe.with_name("pythonw.exe")
    return f'"{windowless if windowless.is_file() else exe}" {_tail(name)}'


def _registry():
    import winreg
    return winreg


def _set_run(name: str, command: str | None) -> bool:
    """Write or (None) delete the Run entry; False when there was nothing to delete."""
    reg = _registry()
    with reg.CreateKeyEx(reg.HKEY_CURRENT_USER, RUN_KEY, 0, reg.KEY_SET_VALUE) as key:
        if command is not None:
            reg.SetValueEx(key, name, 0, reg.REG_SZ, command)
            return True
        try:
            reg.DeleteValue(key, name)
        except FileNotFoundError:
            return False
        return True


def _in_run(name: str) -> bool:
    reg = _registry()
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, RUN_KEY) as key:
            reg.QueryValueEx(key, name)
    except FileNotFoundError:
        return False
    return True


def _start_windows(name: str) -> bool:
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    try:
        subprocess.Popen(windows_command(name), creationflags=flags, close_fds=True, cwd=Path.home(),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError:
        return False
    return True


# --- every system ----------------------------------------------------------------------------------

def installed(name: str) -> bool:
    if system.windows():
        return _in_run(name)
    return (_agent_file(name) if system.mac() else _systemd_file(name)).is_file()


def write(name: str) -> Path | None:
    """Register the service to start at login. Returns the file written (None on Windows, where it is a registry value)."""
    description, command = UNITS[name]
    if system.windows():
        _set_run(name, windows_command(name))
        return None
    pm = _pm()
    if system.mac():
        path = _agent_file(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            # launchd starts with a bare PATH: keep this one, so Homebrew's pdftotext and llm_cmd are found
            plistlib.dump({"Label": f"dev.prod-max.{name}", "ProgramArguments": [pm, *command.split()],
                           "RunAtLoad": True, "KeepAlive": True,
                           "EnvironmentVariables": {"PATH": os.environ.get("PATH", "")}}, f)
        return path
    path = _systemd_file(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    here = os.environ.get("PATH", "").replace("%", "%%").replace("\\", "\\\\").replace('"', '\\"')
    program = f'"{pm}"' if " " in pm else pm
    path.write_text(
        "[Unit]\n"
        f"Description={description}\n\n"
        "[Service]\n"
        f"ExecStart={program} {command}\n"
        f'Environment="PATH={here}"\n'  # systemd's own PATH misses ~/.local/bin, where llm_cmd often lives
        "Restart=on-failure\n"
        "RestartSec=30\n\n"
        "[Install]\n"
        "WantedBy=default.target\n", encoding="utf-8")
    return path


def by_hand(name: str) -> str:
    """The command that starts an installed service, for when start() couldn't."""
    if system.windows():
        return f"pm service start {name.removeprefix('pm-')}"
    if system.mac():
        return f"launchctl load -w {_agent_file(name)}"
    return f"systemctl --user daemon-reload && systemctl --user enable --now {name}"


def stop(name: str) -> bool:
    if system.windows():
        shell = shutil.which("powershell") or shutil.which("pwsh")
        return bool(shell) and _call([shell, "-NoProfile", "-NonInteractive", "-Command", _STOP],
                                     env={**os.environ, "PM_MATCH": _tail(name)})
    if system.mac():
        return _call(["launchctl", "unload", str(_agent_file(name))])
    return _call(["systemctl", "--user", "stop", name])


def start(name: str) -> bool:
    """Start (or restart, so it runs the current code) an installed service."""
    if system.windows():
        stop(name)
        return _start_windows(name)
    if system.mac():
        stop(name)
        return _call(["launchctl", "load", "-w", str(_agent_file(name))])
    return (_call(["systemctl", "--user", "daemon-reload"]) and _call(["systemctl", "--user", "enable", name])
            and _call(["systemctl", "--user", "restart", name]))


def install(name: str) -> list[str]:
    path = write(name)
    lines = [f"wrote {path}" if path else f"{name} starts when you sign in to Windows"]
    if start(name):
        return [*lines, f"started {name}"]
    return [*lines, f"start it: {by_hand(name)}"]


def uninstall(name: str) -> bool:
    """Stop the service and forget it; False when it wasn't installed."""
    if not installed(name):
        return False
    stop(name)
    if system.windows():
        return _set_run(name, None)
    if system.mac():
        _agent_file(name).unlink()
        return True
    _call(["systemctl", "--user", "disable", name])
    _systemd_file(name).unlink()
    _call(["systemctl", "--user", "daemon-reload"])
    return True
