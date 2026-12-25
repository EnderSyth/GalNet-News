"""X4's own map icons, decoded in memory from the player's installed game.

The artwork belongs to Egosoft, so it is never written to disk or shipped with GalNet News.
Without a readable game folder the map draws its own simple shapes instead.
"""
import gzip
import json
import re
import struct
import sys
import threading
import zlib
from pathlib import Path

CONFIG = Path(__file__).resolve().parent.parent / "config.json"
FOLDER = b"assets/textures/ui/"
WANTED = re.compile(rb"assets/textures/ui/(?:map_objects/(mapob_\w+)|shipicon/(ship_\w+))\.(?:gz|dds)", re.I)
SIDE = 128  # Every map icon is 128 pixels square.
LIMIT = 1 << 20
_lock, _sheet = threading.Lock(), None


def entries(game):
    """Find each icon in the game's catalogs. A .cat line is "path size time md5" and the .dat
    holds the contents in the same order. Later catalogs replace earlier files."""
    found = {}
    for catalog in sorted(p for p in Path(game).glob("*.cat") if re.fullmatch(r"\d+", p.stem)):
        listing = catalog.read_bytes()
        if FOLDER not in listing:
            continue
        offset = 0
        for line in listing.splitlines():
            name, size, _, _ = line.rsplit(b" ", 3)
            match = WANTED.fullmatch(name)
            if match:
                found[(match[1] or match[2]).decode().lower()] = catalog.with_suffix(".dat"), offset, int(size)
            offset += int(size)
    return found


def dxt5(data):
    """Gray and alpha of a block-compressed texture. The icons have no color of their own."""
    out = bytearray(SIDE * SIDE * 2)
    for block in range(SIDE * SIDE // 16):
        a0, a1, alphas, c0, c1, colors = struct.unpack_from("<BB6sHHI", data, block * 16)
        alphas = int.from_bytes(alphas, "little")
        if a0 > a1:
            alpha = [a0, a1, *(((7 - i) * a0 + i * a1) // 7 for i in range(1, 7))]
        else:
            alpha = [a0, a1, *(((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)), 0, 255]
        # Green has the most bits, so it is the best single reading of a gray.
        g0, g1 = ((c >> 5 & 63) * 255 // 63 for c in (c0, c1))
        gray = [g0, g1, (2 * g0 + g1) // 3, (g0 + 2 * g1) // 3]
        start = (block // (SIDE // 4) * 4 * SIDE + block % (SIDE // 4) * 4) * 2
        for i in range(16):
            at = start + (i // 4 * SIDE + i % 4) * 2
            out[at], out[at + 1] = gray[colors >> 2 * i & 3], alpha[alphas >> 3 * i & 7]
    return bytes(out)


def decode(raw):
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    height, width = struct.unpack_from("<II", raw, 12)
    bits, red, green, blue, alpha = struct.unpack_from("<5I", raw, 88)
    if raw[:4] != b"DDS " or (width, height) != (SIDE, SIDE):
        raise ValueError("unexpected texture")
    if raw[84:88] == b"DXT5":
        return dxt5(raw[128:])
    if (bits, red, green, blue, alpha) != (32, 0xFF0000, 0xFF00, 0xFF, 0xFF000000):
        raise ValueError("unexpected pixel format")
    out, pixels = bytearray(SIDE * SIDE * 2), raw[128:128 + SIDE * SIDE * 4]
    out[::2], out[1::2] = pixels[1::4], pixels[3::4]
    return bytes(out)


def png(width, height, rows):
    def chunk(kind, body):
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))
    data = b"".join(b"\0" + row for row in rows)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 4, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(data, 6)) + chunk(b"IEND", b""))


def build(game, columns=12):
    icons = {}
    for name, (archive, offset, size) in sorted(entries(game).items()):
        try:
            with archive.open("rb") as file:
                file.seek(offset)
                icons[name] = decode(file.read(min(size, LIMIT)))
        except (OSError, EOFError, ValueError, IndexError, struct.error, zlib.error):
            pass  # One odd texture must not hide the others.
    if not icons:
        raise ValueError("no map icons in this game folder")
    stride, blank, rows = SIDE * 2, bytes(SIDE * 2), []
    pixels = list(icons.values())
    for first in range(0, len(pixels), columns):
        line = pixels[first:first + columns]
        for y in range(SIDE):
            rows.append(b"".join(p[y * stride:(y + 1) * stride] for p in line) + blank * (columns - len(line)))
    index = {name: [i % columns * SIDE, i // columns * SIDE] for i, name in enumerate(icons)}
    return png(columns * SIDE, len(rows), rows), json.dumps(dict(side=SIDE, icons=index)).encode()


def game_folder():
    if getattr(sys, "frozen", False):
        # X4 Foundations/extensions/galnet_bridge/companion/GalNet.exe
        folder = Path(sys.executable).resolve().parent
        game = folder.parent.parent.parent
        if (game / "X4.exe").is_file():
            return game
    return Path(json.loads(CONFIG.read_text(encoding="utf-8-sig"))["gamePath"])


def sheet():
    """The picture and its index, or None. Read once, on the first visit to the map."""
    global _sheet
    with _lock:
        if _sheet is None:
            try:
                _sheet = build(game_folder())
            except (OSError, ValueError, KeyError, TypeError):
                _sheet = ()
        return _sheet or None
