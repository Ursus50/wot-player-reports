"""Read the v1.0.12 ZIP without extracting or running any mod code."""
import argparse
import ast
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "mods/configs/wot.player_reports/companion/"
PATHS = b"python314.zip\r\n.\r\n..\\packages\r\n..\r\n"


def check(ok, label):
    if not ok:
        raise SystemExit("FAIL: " + label)


def upstream_files(sources, excluded):
    files = {}
    for package, (url, digest) in sources.items():
        check(url.startswith(("https://www.python.org/ftp/python/", "https://files.pythonhosted.org/")),
              "Unexpected runtime source")
        with urlopen(url, timeout=60) as response:
            data = response.read()
        check(sha256(data).hexdigest() == digest, url)
        folder = "python/" if package == "python" else "packages/"
        with ZipFile(BytesIO(data)) as original:
            for info in original.infolist():
                name = info.filename
                if info.is_dir() or name == "python314._pth":
                    continue
                if package == "playwright" and name.removeprefix("playwright/").startswith(excluded):
                    continue
                if package == "greenlet" and ".dist-info/" not in name:
                    if not (name.startswith("greenlet/") and name.count("/") == 1 and name.endswith((".py", ".pyd"))):
                        continue
                files[folder + name] = sha256(original.read(info)).digest()
        print("Checked upstream archive:", url.rsplit("/", 1)[-1])
    return files


def verify(path, upstream=False):
    # Read the literal file list and download pins without importing build.py.
    tree = ast.parse((ROOT / "build.py").read_text(encoding="utf-8"))
    settings = {n.targets[0].id: ast.literal_eval(n.value) for n in tree.body
                if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)
                and n.targets[0].id in ("HELPER_SOURCES", "RUNTIME", "DEPENDENCY_LICENSES", "PLAYWRIGHT_EXCLUDES")}
    expected = set(settings["HELPER_SOURCES"])
    expected.update("locales/" + p.name for p in (ROOT / "locales").glob("*.json"))
    original = upstream_files(settings["RUNTIME"], settings["PLAYWRIGHT_EXCLUDES"]) if upstream else {}
    runtime = set()
    with ZipFile(path) as archive:
        names = archive.namelist()
        check(len(names) == len({n.casefold() for n in names}), "Duplicate entry")
        for name in names:
            check("\\" not in name and ":" not in name and not set(name.split("/")) & {"", ".", ".."}, name)
            if not name.startswith(PREFIX):
                continue
            relative = name[len(PREFIX):]
            data = archive.read(name)
            if relative in expected:
                check(data == (ROOT / relative).read_bytes(), relative)
                expected.remove(relative)
            elif relative == "python/python314._pth":
                check(data == PATHS, relative)
            elif relative.startswith("licenses/"):
                source = settings["DEPENDENCY_LICENSES"].get(relative[9:])
                check(source and sha256(data).hexdigest() == source[1], relative)
            else:
                check(relative.startswith(("python/", "packages/")), relative)
                if upstream:
                    check(sha256(data).digest() == original.get(relative), relative)
                runtime.add(relative)
        check(not expected, "Missing sources: " + ", ".join(sorted(expected)))
        check(PREFIX + "python/python314._pth" in names, "Missing import path configuration")
        required = set(original) if upstream else {
            "python/python.exe", "python/python314.dll", "python/python314.zip",
            "packages/playwright/driver/node.exe", "packages/playwright/driver/package/cli.js",
            "packages/greenlet/_greenlet.cp314-win_amd64.pyd",
        }
        missing = required - runtime
        check(not missing, "Missing runtime files: " + ", ".join(sorted(missing)))
    print("PASS: helper source and locale files match the source tree. Import path checked.")
    if upstream:
        print(f"PASS: {len(runtime)} shipped runtime files match upstream bytes.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--upstream", action="store_true", help="Download and compare Python and both wheels")
    args = parser.parse_args()
    verify(args.archive, args.upstream)
