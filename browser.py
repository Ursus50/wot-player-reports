from pathlib import Path
import os
import re
import winreg

CHOICE_KEY = r"Software\Microsoft\Windows\Shell\Associations\UrlAssociations\https\UserChoice"
CHROMIUM_EXECUTABLES = {
    "chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "vivaldi.exe",
    "chromium.exe", "launcher.exe",
}


class UnsupportedDefaultBrowser(ValueError):
    pass


def _configured_browser():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHOICE_KEY) as key:
            program = winreg.QueryValueEx(key, "ProgId")[0]
        if not isinstance(program, str) or not program.strip() or "\0" in program:
            raise UnsupportedDefaultBrowser("Nieprawidłowy identyfikator przeglądarki HTTPS.")
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, program + r"\shell\open\command") as key:
            command = winreg.QueryValueEx(key, None)[0]
        if not isinstance(command, str) or "\0" in command:
            raise UnsupportedDefaultBrowser("Nieprawidłowe polecenie przeglądarki HTTPS.")
        command = os.path.expandvars(command)
    except OSError as exc:
        raise UnsupportedDefaultBrowser("Nie udało się odczytać domyślnej przeglądarki HTTPS.") from exc

    match = re.match(r'^\s*(?:"([^"]+\.exe)"|(.+?\.exe))(?=\s|$)', command, re.IGNORECASE)
    if not match:
        raise UnsupportedDefaultBrowser("Nie udało się ustalić ścieżki do przeglądarki.")
    path = Path(match[1] or match[2])
    executable = path.name.lower()
    if (
        executable not in CHROMIUM_EXECUTABLES or not path.is_absolute() or not path.is_file()
        or (executable == "launcher.exe" and not program.lower().startswith("opera"))
    ):
        raise UnsupportedDefaultBrowser("Domyślna przeglądarka nie obsługuje odizolowanego logowania moda.")
    return path


def default_browser():
    """Prefer the HTTPS handler, then look for Edge in standard installation folders."""
    try:
        return _configured_browser()
    except UnsupportedDefaultBrowser:
        for variable in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432", "LOCALAPPDATA"):
            root = Path(os.environ.get(variable, ""))
            if not root.is_absolute() or not root.drive.endswith(":"):
                continue
            edge = root / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if edge.is_file():
                return edge
        raise


def launch_browser(playwright, *, headless):
    return playwright.chromium.launch(executable_path=default_browser(), headless=headless, chromium_sandbox=True)
