"""Verify the v1.0.9 release against a local source tree. No downloads or game access."""

import argparse
import json
import os
import platform
import subprocess
import sys
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

REVIEW = Path(__file__).resolve().parent
REFERENCE = json.loads((REVIEW / "manifest-v1.0.9.json").read_text(encoding="utf-8"))


def check(ok, label):
    if not ok:
        raise SystemExit("FAIL: " + label)


def verify_digest(data, expected, label):
    actual = sha256(data).hexdigest()
    check(actual == expected, f"{label} SHA-256 {actual}, expected {expected}")


def zip_contents(data):
    with ZipFile(BytesIO(data)) as archive:
        names = archive.namelist()
        check(len(names) == len(set(names)), "duplicate base_library.zip member")
        return {name: archive.read(name) for name in names}


def compare_runtime(archive, portable):
    prefix = REFERENCE["executable"].removesuffix("wot-report.exe")
    files = [
        name
        for name in archive.namelist()
        if name.startswith(prefix)
        and not name.startswith(prefix + "_internal/licenses/")
    ]
    for name in files:
        relative = name.removeprefix(prefix)
        rebuilt = (portable / relative).read_bytes()
        shipped = archive.read(name)
        if relative == "_internal/base_library.zip":
            entries = zip_contents(shipped)
            check(entries == zip_contents(rebuilt), relative + " members")
            print(
                f"PASS: {relative} ({len(entries)} member names and contents, "
                f"container bytes identical: {shipped == rebuilt})"
            )
        else:
            check(
                shipped == rebuilt,
                f"{relative} differs, rebuilt SHA-256 {sha256(rebuilt).hexdigest()}",
            )
    print(
        f"PASS: {len(files) - 1} byte-identical runtime files including wot-report.exe"
    )


def build_and_compare(source, archive):
    env = REFERENCE["comparison_environment"]
    check(
        sys.platform == "win32"
        and sys.maxsize > 2**32
        and platform.machine() == env["arch"]
        and platform.python_version() == env["python"],
        "use CPython 3.14.11 on Windows x64",
    )
    for package, expected in env["packages"].items():
        check(
            version(package) == expected,
            f"install {package}=={expected} from requirements.lock",
        )

    with TemporaryDirectory(prefix="wgmods-8389-") as directory:
        root = Path(directory)
        clean = root / "src"
        for name, expected in REFERENCE["source_sha256"].items():
            data = (source / name).read_bytes()
            verify_digest(data, expected, name)
            target = clean / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        print(
            "PASS: checked source inputs. Building in a temporary directory.",
            flush=True,
        )
        # Reuse the tagged build function, including its local --help smoke test.
        build = (
            "from pathlib import Path; import sys; sys.path.insert(0, str(Path.cwd())); "
            "import build; build.build_companion(Path.cwd().parent)"
        )
        subprocess.run(
            [sys.executable, "-I", "-B", "-c", build],
            cwd=clean,
            check=True,
            env=dict(os.environ, SOURCE_DATE_EPOCH=str(REFERENCE["pe_timestamp"])),
        )
        compare_runtime(archive, root / "portable" / "wot-report")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "archive", type=Path, help="Original WoT Player Reports v1.0.9 release ZIP"
    )
    parser.add_argument(
        "--source", type=Path, default=REVIEW.parent, help="Root of the v1.0.9 sources"
    )
    parser.add_argument(
        "--hash-only",
        action="store_true",
        help="Identify the archive and EXE without building",
    )
    args = parser.parse_args()

    raw = args.archive.read_bytes()
    verify_digest(raw, REFERENCE["archive_sha256"], "release ZIP")
    with ZipFile(BytesIO(raw)) as archive:
        exe = archive.read(REFERENCE["executable"])
        verify_digest(exe, REFERENCE["exe_sha256"], "shipped EXE")
        check(len(exe) == REFERENCE["exe_bytes"], "EXE length")
        print("PASS: release ZIP and EXE SHA-256 match v1.0.9")
        if not args.hash_only:
            build_and_compare(args.source, archive)


if __name__ == "__main__":
    main()
