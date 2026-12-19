import errno
import io
import json
import os
from tempfile import mkstemp


DEFAULT_LANGUAGE = "en"
REPORT_SETTINGS_FILE = "report-settings.json"
DEFAULT_REPORT_SETTINGS = {
    "drowningTemplate": u"",
    "blockingTemplate": u"",
    "crashTemplate": u"",
    "countdownTime": False,
    "autoArtilleryDraft": False,
}
TEMPLATE_LIMIT = 2000


def _ensure_directory(directory):
    try:
        os.makedirs(directory)
    except OSError as exc:
        if exc.errno != errno.EEXIST or not os.path.isdir(directory):
            raise


def read_language(directory):
    try:
        with io.open(os.path.join(directory, "language.txt"), encoding="ascii") as source:
            return source.read(32).strip()
    except (IOError, UnicodeError):
        return DEFAULT_LANGUAGE


def save_language(directory, language):
    _ensure_directory(directory)
    with io.open(os.path.join(directory, "language.txt"), "wb") as target:
        target.write(language.encode("ascii") + b"\n")


def _valid_setting(value, default):
    if isinstance(default, bool):
        return type(value) is bool
    return isinstance(value, type(u"")) and len(value) <= TEMPLATE_LIMIT


def read_report_settings(directory):
    path = os.path.join(directory, REPORT_SETTINGS_FILE)
    for candidate in (path, path + ".previous"):
        try:
            with io.open(candidate, encoding="utf-8") as source:
                data = json.loads(source.read(98304))
        except (IOError, ValueError):
            continue
        if isinstance(data, dict):
            return {key: data[key] if _valid_setting(data.get(key), default) else default
                    for key, default in DEFAULT_REPORT_SETTINGS.items()}
    return dict(DEFAULT_REPORT_SETTINGS)


def save_report_settings(directory, data):
    if not isinstance(data, dict) or set(data) != set(DEFAULT_REPORT_SETTINGS):
        raise ValueError("Invalid report settings.")
    for key, default in DEFAULT_REPORT_SETTINGS.items():
        if not _valid_setting(data[key], default):
            raise ValueError("Invalid report setting: " + key)
    _save_json(directory, REPORT_SETTINGS_FILE, data)


def _save_json(directory, filename, data):
    _ensure_directory(directory)
    path = os.path.join(directory, filename)
    fd, temporary = mkstemp(dir=directory, suffix=".settings.tmp")
    try:
        with os.fdopen(fd, "wb") as target:
            target.write(json.dumps(data, ensure_ascii=True).encode("ascii"))
        if hasattr(os, "replace"):
            os.replace(temporary, path)
        else:
            # The game's Python 2 has no replace operation. Keep the last complete file readable.
            previous = path + ".previous"
            if os.path.exists(path):
                if os.path.exists(previous):
                    os.unlink(previous)
                os.rename(path, previous)
            try:
                os.rename(temporary, path)
            except OSError:
                if os.path.exists(previous) and not os.path.exists(path):
                    os.rename(previous, path)
                raise
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)
