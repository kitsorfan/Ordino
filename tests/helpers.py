"""Makes photos and archives for the tests."""

import os
import struct
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

_shade = 0


def photo(path: Path, when: str | None = None, camera: str = "Canon", modified: str | None = None) -> Path:
    """A small JPEG, unlike any other, taken at when ("2026-12-10 18:00:00")."""
    global _shade
    _shade += 1
    path.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGB", (32, 24), (_shade % 256, _shade // 256 % 256, 90))
    exif = Image.Exif()
    exif[0x010E] = f"photo {_shade}"
    exif[0x0110] = camera
    if when:
        exif.get_ifd(0x8769)[0x9003] = when.replace("-", ":")
    image.save(path, "JPEG", exif=exif)
    stamp = datetime.fromisoformat(modified or when or "2026-12-20 12:00:00").timestamp()
    os.utime(path, (stamp, stamp))
    return path


def video(path: Path, when: datetime, modified: float | None = None) -> Path:
    """The start of an MP4 whose clock says when."""
    path.parent.mkdir(parents=True, exist_ok=True)
    seconds = int((when - datetime(1904, 1, 1, tzinfo=when.tzinfo)).total_seconds())
    mvhd = struct.pack(">I4sIII", 108, b"mvhd", 0, seconds, seconds) + bytes(88)
    data = struct.pack(">I4s", 16, b"ftyp") + b"isom\0\0\0\0" + struct.pack(">I4s", 24, b"mdat") + os.urandom(16)
    path.write_bytes(data + struct.pack(">I4s", 8 + len(mvhd), b"moov") + mvhd)
    if modified is None:
        modified = when.replace(tzinfo=when.tzinfo or timezone.utc).timestamp()
    os.utime(path, (modified, modified))
    return path


def tree(root: Path) -> dict[str, bytes]:
    """Every file under root and what's in it, but for the app's own."""
    return {
        p.relative_to(root).as_posix(): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file() and ".ordino" not in p.relative_to(root).parts
    }
