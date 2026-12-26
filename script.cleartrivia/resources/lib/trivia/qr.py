# -*- coding: utf-8 -*-
"""QR code pictures. PNG writer after ClearYouTube's qr.py (GPL-3.0-only)."""
import hashlib
import os
import struct
import zlib


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png(rows, scale=12, border=3):
    width = (len(rows) + 2 * border) * scale
    margin = b"\xff" * (border * scale)
    quiet = [b"\x00" + b"\xff" * width] * (border * scale)
    lines = list(quiet)
    for row in rows:
        lines += [b"\x00" + margin + b"".join((b"\x00" if d else b"\xff") * scale for d in row) + margin] * scale
    lines += quiet
    return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, width, 8, 0, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(b"".join(lines), 9)) + _chunk(b"IEND", b""))


def image(text, folder):
    """Path of the picture. Named after the text, as Kodi remembers pictures by name."""
    import pyqrcode

    os.makedirs(folder, exist_ok=True)
    for old in os.listdir(folder):
        if old.startswith("qr-"):
            os.remove(os.path.join(folder, old))
    path = os.path.join(folder, "qr-%s.png" % hashlib.sha1(text.encode()).hexdigest()[:12])
    with open(path, "wb") as f:
        f.write(png(pyqrcode.create(text, error="M").code))
    return path
