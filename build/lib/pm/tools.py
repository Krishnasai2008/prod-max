"""The optional programs pm uses, and how to install each one on this system."""
import shutil
import sys
from dataclasses import dataclass

from pm import system


@dataclass(frozen=True)
class Tool:
    name: str
    use: str
    package: dict[str, str]  # package manager -> package; missing: that manager has nothing for it


_POPPLER = {"apt": "poppler-utils", "dnf": "poppler-utils", "pacman": "poppler", "zypper": "poppler-tools",
            "apk": "poppler-utils", "brew": "poppler", "winget": "oschwartz10612.Poppler"}
_ALL = (
    Tool("pdftotext", "text from PDFs, for search and excerpts", _POPPLER),
    Tool("pdfinfo", "page counts of PDFs", _POPPLER),
    Tool("pdftoppm", "PDF pages as pictures in the app, and OCR", _POPPLER),
    Tool("tesseract", "OCR for scanned PDFs",
         {"apt": "tesseract-ocr", "dnf": "tesseract", "pacman": "tesseract tesseract-data-eng",
          "zypper": "tesseract-ocr", "apk": "tesseract-ocr tesseract-ocr-data-eng", "brew": "tesseract",
          "winget": "UB-Mannheim.TesseractOCR"}),
    Tool("git", "what changed between a failing and a passing pm run",
         {**dict.fromkeys(("apt", "dnf", "pacman", "zypper", "apk", "brew"), "git"), "winget": "Git.Git"}),
)
_NODE = Tool("node", "only for LearnHarness's pm-bridge plugin and pm's own tests",
             {**dict.fromkeys(("apt", "dnf", "pacman", "zypper", "apk"), "nodejs"), "brew": "node",
              "winget": "OpenJS.NodeJS.LTS"})
_LINUX = (
    Tool("notify-send", "desktop nudges", {"apt": "libnotify-bin", "dnf": "libnotify", "pacman": "libnotify",
                                           "zypper": "libnotify-tools", "apk": "libnotify"}),
    Tool("xdg-open", "opening files and links", dict.fromkeys(("apt", "dnf", "pacman", "zypper", "apk"), "xdg-utils")),
)
_BUILT_IN = {"darwin": (Tool("osascript", "desktop nudges", {}), Tool("open", "opening files and links", {})),
             "win32": (Tool("powershell", "desktop nudges", {}),)}
_INSTALL = {"apt": "sudo apt install {}", "dnf": "sudo dnf install {}", "pacman": "sudo pacman -S {}",
            "zypper": "sudo zypper install {}", "apk": "sudo apk add {}", "brew": "brew install {}",
            "winget": "winget install --id {} -e"}


def tools() -> tuple[Tool, ...]:
    return (*_ALL, *_BUILT_IN.get(sys.platform, _LINUX), _NODE)


def manager() -> str | None:
    names = ("winget",) if system.windows() else ("brew",) if system.mac() else ("apt", "dnf", "pacman", "zypper", "apk")
    found = next((name for name in names if shutil.which(name)), None)
    # the usual one is worth naming even when it isn't there yet; on Linux there is no usual one
    return found or ("winget" if system.windows() else "brew" if system.mac() else None)


def install_command(tool: Tool) -> str | None:
    name = manager()
    package = tool.package.get(name) if name else None
    return _INSTALL[name].format(package) if package else None


def missing(names: tuple[str, ...] | None = None) -> list[Tool]:
    return [t for t in tools() if (names is None or t.name in names) and system.which(t.name) is None]
