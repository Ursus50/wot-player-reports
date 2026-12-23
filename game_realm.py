"""Read WoT's installed realm without loading or executing game code."""
from io import BytesIO
from pathlib import Path
from struct import pack, unpack
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as ZlibError


REALM_ENTRY = "scripts/common/realm.pyc"
MAX_BYTES = 4096


def read_realm(data):
    """Accept only a Python 2.7 module containing CURRENT_REALM = <bytes>."""
    stream = BytesIO(data)

    def take(size):
        value = stream.read(size)
        if len(value) != size:
            raise ValueError("Truncated realm record")
        return value

    def expect(value):
        if take(len(value)) != value:
            raise ValueError("Unexpected realm module structure")

    def string():
        if take(1) not in (b"s", b"t"):  # Plain or interned Python 2 string
            raise ValueError("Expected a byte string")
        size = unpack("<I", take(4))[0]
        if size > MAX_BYTES:
            raise ValueError("Oversized string")
        return take(size)

    expect(b"\x03\xf3\r\n")  # Python 2.7 magic
    take(4)  # Build timestamp
    expect(b"c" + pack("<4I", 0, 0, 1, 64))  # Module code object header
    # LOAD_CONST 0, STORE_NAME 0, LOAD_CONST 1, RETURN_VALUE
    if string() != b"d\x00\x00Z\x00\x00d\x01\x00S":
        raise ValueError("Unexpected realm assignment")
    expect(b"(" + pack("<I", 2))  # Constants: realm and None
    realm = string()
    expect(b"N(" + pack("<I", 1))
    if string() != b"CURRENT_REALM":
        raise ValueError("Unexpected assignment target")
    expect((b"(" + pack("<I", 0)) * 3)  # No locals, free variables or cells
    string()  # Source filename
    if string() != b"<module>":
        raise ValueError("Expected a module")
    take(4)  # First source line
    string()  # Line number table
    if stream.read(1):
        raise ValueError("Unexpected trailing data")
    return realm


def is_eu_installation():
    """Locate scripts.pkg relative to this installed helper, never the caller's cwd."""
    try:
        folder = Path(__file__).resolve(strict=True).parent
        if tuple(part.lower() for part in folder.parts[-4:]) != ("mods", "configs", "wot.player_reports", "companion"):
            return False
        package = folder.parents[3] / "res" / "packages" / "scripts.pkg"
        with ZipFile(package) as archive:
            matches = [item for item in archive.infolist()
                       if item.filename.replace("\\", "/").lower() == REALM_ENTRY]
            if len(matches) != 1 or matches[0].orig_filename != REALM_ENTRY:
                return False
            item = matches[0]
            if (item.file_size > MAX_BYTES or item.compress_size > MAX_BYTES
                    or item.compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
                return False
            with archive.open(item) as source:
                data = source.read(MAX_BYTES + 1)
            return len(data) == item.file_size and read_realm(data) == b"EU"
    except (OSError, ValueError, BadZipFile, RuntimeError, EOFError, ZlibError):
        return False
