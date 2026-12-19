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


def default_browser():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHOICE_KEY) as key:
            program = winreg.QueryValueEx(key, "ProgId")[0]
        with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, program + r"\shell\open\command") as key:
            command = os.path.expandvars(winreg.QueryValueEx(key, None)[0])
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


def launch_browser(playwright, *, headless):
    return playwright.chromium.launch(executable_path=default_browser(), headless=headless, chromium_sandbox=True)
