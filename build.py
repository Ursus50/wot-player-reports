import argparse
from hashlib import file_digest, sha256
from importlib.metadata import distribution
import json
from pathlib import Path
from string import Formatter
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parent
VERSION = "1.0.8"
MOD_ID = "wot.player_reports"
GAME_VERSION = "2.4.2.2"
COMPANION_NAME = "wot-report"
# Only the Chromium driver is used. Browsers are provided by the player.
PLAYWRIGHT_EXCLUDES = (
    "py.typed",
    "driver/README.md",
    "driver/package/README.md",
    "driver/package/bin/",
    "driver/package/types/",
    "driver/package/index.",
    "driver/package/lib/vite/",
    "driver/package/lib/entry/",
    "driver/package/lib/tools/",
    "driver/package/lib/server/electron/",
    "driver/package/lib/xdg-open",
)
DEPENDENCIES = {
    "net.openwg.gameface_1.2.2.wotmod": (
        "https://gitlab.com/-/project/68695173/uploads/a802bb95952c95d37092baff511bc9e7/net.openwg.gameface_1.2.2.wotmod",
        "2bb65f28663e3ab34b5a1102a1bbd1f6e17a65e1f6a898a8645c4ab732b50184",
    ),
    "me.poliroid.modslistapi_1.8.0.wotmod": (
        "https://gitlab.com/-/project/26509092/uploads/5f859d1552fd2daa7896a28b67e4f132/me.poliroid.modslistapi_1.8.0.wotmod",
        "c6e4a1d9476b0195c3b4fab392cf5d68c00f1d02fd79e29bd7424ebda88b498c",
    ),
}
DEPENDENCY_LICENSES = {
    "Gameface-MIT.txt": (
        "https://gitlab.com/openwg/wot.gameface/-/raw/v1.2.2/LICENSE",
        "ae7fdf07fd99a0c2c616ace3d07b50d7063a33a3bc6a9173098aa75bc93833a9",
    ),
    "ModsList-MIT.txt": (
        "https://gitlab.com/wot-public-mods/mods-list/-/raw/v1.8.0/LICENSE.md",
        "1940da49f77ec814dacb5cdaee901f511552c663c07353a812fed833e44e6eaf",
    ),
}

TEMPLATE_FIELDS = {
    "attachment": {"file"},
    "descriptionWithVehicle": {"player", "vehicle", "time", "map"},
    "descriptionWithoutVehicle": {"player", "time", "map"},
    "descriptionRemainingWithVehicle": {"player", "vehicle", "time", "map"},
    "descriptionRemainingWithoutVehicle": {"player", "time", "map"},
    "crashWithVehicle": {"player", "vehicle", "time", "map"},
    "crashWithoutVehicle": {"player", "time", "map"},
    "crashRemainingWithVehicle": {"player", "vehicle", "time", "map"},
    "crashRemainingWithoutVehicle": {"player", "time", "map"},
    "blockingWithVehicle": {"player", "vehicle"},
    "blockingWithoutVehicle": {"player"},
    "settingsTemplatesHint": {"player", "vehicle", "map", "time"},
}

SETTINGS_TEXTS_WITH_FALLBACK = (
    "draftSaveError", "sessionPending", "sessionCheck",
    "deferSend", "deferHint", "deferredQueued", "deferredReview", "pendingReplay",
    "queueWaiting", "queueSaveError",
    "settingsClockRemaining", "settingsClockHint", "settingsAutoArtillery", "settingsAutoArtilleryHint",
    "settingsTemplatesHint", "settingsDrowningTemplate", "settingsBlockingTemplate", "settingsResetTemplate",
    "settingsClearTemplate", "settingsSave", "settingsSaved", "settingsSaveError", "timeRemaining", "remainingTimeRequired",
)


def compile_catalogs(compilation_dir):
    catalogs = {
        path.stem: json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((ROOT / "locales").glob("*.json"))
    }
    keys = catalogs["en"].keys()
    for language, catalog in catalogs.items():
        for key in SETTINGS_TEXTS_WITH_FALLBACK:
            catalog.setdefault(key, catalogs["en"][key])
        if catalog.keys() != keys:
            raise ValueError(f"{language}: missing or extra translation keys")
        for key, value in catalog.items():
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{language}: missing text for {key}")
            fields = {field for _, field, _, _ in Formatter().parse(value) if field is not None}
            if fields != TEMPLATE_FIELDS.get(key, set()):
                raise ValueError(f"{language}: invalid placeholders for {key}")
    source = compilation_dir / "wot_drowning_report_i18n.py"
    source.write_text(
        "from __future__ import unicode_literals\n\nCATALOGS = "
        + json.dumps(catalogs, ensure_ascii=True, indent=4) + "\n",
        encoding="ascii",
    )
    return source


class HTTPSRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlsplit(newurl).scheme != "https":
            raise ValueError("Dependencies require HTTPS.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_dependency(url, expected_hash):
    if (url, expected_hash) not in (*DEPENDENCIES.values(), *DEPENDENCY_LICENSES.values()):
        raise ValueError("Unknown dependency.")
    if urlsplit(url).scheme != "https":
        raise ValueError("Dependencies require HTTPS.")
    with build_opener(HTTPSRedirects).open(url, timeout=30) as response:
        content = response.read()
    if sha256(content).hexdigest() != expected_hash:
        raise ValueError(f"Checksum mismatch: {url}")
    return content


def build_companion(workspace):
    subprocess.run([
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--onedir", "--console", "--noupx",
        "--name", COMPANION_NAME, "--distpath", str(workspace / "portable"),
        "--workpath", str(workspace / "pyinstaller-work"), "--specpath", str(workspace),
        "--add-data", f"{ROOT / 'locales' / 'pl.json'}:locales",
        str(ROOT / "companion.py"),
    ], check=True, cwd=ROOT)
    portable = workspace / "portable" / COMPANION_NAME
    subprocess.run([portable / f"{COMPANION_NAME}.exe", "--help"], check=True, stdout=subprocess.DEVNULL)
    return portable


def build_release(package, portable):
    release = package.with_name(f"WoT-Player-Reports-v{VERSION}.zip")
    companion = f"mods/configs/{MOD_ID}/companion"
    notices = f"{companion}/_internal/licenses"
    upstream = {name: fetch_dependency(*source) for name, source in DEPENDENCIES.items()}
    licenses = {name: fetch_dependency(*source) for name, source in DEPENDENCY_LICENSES.items()}
    staged = release.with_suffix(".tmp")
    try:
        with ZipFile(staged, "w", compression=ZIP_DEFLATED, compresslevel=9) as archive:
            archive.write(package, f"mods/{GAME_VERSION}/{package.name}")
            for name, data in upstream.items():
                archive.writestr(f"mods/{GAME_VERSION}/{name}", data)
            for path in sorted(portable.rglob("*")):
                if path.is_file():
                    target = path.relative_to(portable).as_posix()
                    if target.removeprefix("_internal/playwright/").startswith(PLAYWRIGHT_EXCLUDES):
                        continue
                    archive.write(path, f"{companion}/{target}")
            archive.write(ROOT / "INSTALL.md", "INSTALL.txt")
            for name, data in licenses.items():
                archive.writestr(f"{notices}/{name}", data)
            archive.write(Path(sys.base_prefix) / "LICENSE.txt", f"{notices}/CPython.txt")
            for name in ("playwright", "greenlet"):
                package_metadata = distribution(name)
                for path in package_metadata.files:
                    if path.parts[0].endswith(".dist-info") and len(path.parts) > 2 and path.parts[1] == "licenses":
                        archive.write(package_metadata.locate_file(path), f"{notices}/{name}/{path.name}")
        with staged.open("rb") as source:
            checksum = file_digest(source, "sha256").hexdigest()
        staged.replace(release)
        release.with_suffix(".zip.sha256").write_text(f"{checksum}  {release.name}\n", encoding="ascii")
    finally:
        staged.unlink(missing_ok=True)
    return release


def build_mod(dest, bytecode_files):
    with ZipFile(dest, "w") as archive:
        for bytecode in bytecode_files:
            archive.write(bytecode, f"res/scripts/client/gui/mods/{bytecode.name}")
        archive.write(ROOT / "report_layout.json", f"res/gui/gen_resources/{MOD_ID}.json")
        for name in ("ReportForm.html", "ReportForm.js"):
            archive.write(ROOT / name, f"res/gui/gameface/mods/wot_drowning_report/{name}")
        archive.writestr("meta.xml", f"<root><id>{MOD_ID}</id><version>{VERSION}</version>"
                         "<name>WoT Player Reports</name>"
                         "<description>Prepare and confirm a Player Support report in-game</description></root>")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("python27", type=Path, help="Ścieżka do python.exe w wersji 2.7")
    args = parser.parse_args()
    compiler = str(args.python27.resolve())
    version = subprocess.check_output([compiler, "-c", "import sys; print(sys.version[:3])"])
    if version.strip() != b"2.7":
        parser.error("Klient WoT wymaga Pythona 2.7 do kompilacji moda.")
    dest = ROOT / "dist" / f"{MOD_ID}_{VERSION}.wotmod"
    dest.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        compilation_dir = Path(tmp)
        sources = (
            ROOT / "mod_drowning_report.py",
            ROOT / "wot_drowning_report_queue.py",
            ROOT / "wot_drowning_report_cache.py",
            ROOT / "wot_drowning_report_settings.py",
            ROOT / "wot_drowning_report_status.py",
            compile_catalogs(compilation_dir),
        )
        bytecode_files = []
        for source in sources:
            bytecode = compilation_dir / (source.stem + ".pyc")
            subprocess.run([
                compiler, "-c",
                "import py_compile,sys; py_compile.compile(sys.argv[1], sys.argv[2], "
                "sys.argv[3], doraise=True)",
                str(source), str(bytecode), source.name,
            ], check=True)
            bytecode_files.append(bytecode)
        build_mod(dest, bytecode_files)
        portable = build_companion(compilation_dir)
        release = build_release(dest, portable)
    print(dest)
    print(release)


if __name__ == "__main__":
    main()
