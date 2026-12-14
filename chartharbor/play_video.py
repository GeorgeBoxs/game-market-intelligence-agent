"""Bounded local MP4/MOV identity and declared duration for manual play sessions."""

import hashlib
import os
import stat
from pathlib import Path
from typing import BinaryIO

from .models import ProviderError

_MAX_BYTES = 2 * 1024**3
_MAX_SECONDS = 7200
_MAX_BOXES = 20_000
_INVALID = "Use a finalized local MP4 or MOV video up to 2 GiB and two hours."


def _read(stream: BinaryIO, offset: int, length: int, end: int) -> bytes:
    if offset + length > end:
        raise ProviderError(_INVALID)
    stream.seek(offset)
    data = stream.read(length)
    if len(data) != length:
        raise ProviderError(_INVALID)
    return data


def _movie_time(stream: BinaryIO, offset: int, end: int) -> int:
    version = _read(stream, offset, 1, end)[0]
    if version not in (0, 1):
        raise ProviderError(_INVALID)
    width = 8 if version else 4
    fields = _read(stream, offset + 4 + 2 * width, 4 + width, end)
    scale = int.from_bytes(fields[:4], "big")
    ticks = int.from_bytes(fields[4:], "big")
    if not scale or not 0 < ticks <= _MAX_SECONDS * scale or ticks == 2 ** (width * 8) - 1:
        raise ProviderError(_INVALID)
    return max(1, (ticks * 1000 + scale // 2) // scale)


def _duration(stream: BinaryIO, size: int) -> int:
    # Descend only moov/trak/mdia. Skip codec data, unknown boxes and external references.
    parents = {b"moov": None, b"trak": b"moov", b"mdia": b"trak"}
    stack = [(None, 0, size)]
    movie = video = media = False
    duration = count = 0
    while stack:
        parent, start, end = stack.pop()
        while start < end:
            count += 1
            if count > _MAX_BOXES:
                raise ProviderError(_INVALID)
            header = _read(stream, start, 8, end)
            length = int.from_bytes(header[:4], "big")
            kind = header[4:]
            payload = start + 8
            if length == 1:
                length = int.from_bytes(_read(stream, payload, 8, end), "big")
                payload += 8
            elif length == 0:
                length = size - start
            start += length
            if start < payload or start > end:
                raise ProviderError(_INVALID)
            if kind in parents and parent == parents[kind]:
                if kind == b"moov":
                    if movie:
                        raise ProviderError(_INVALID)
                    movie = True
                stack.append((kind, payload, start))
            elif kind == b"mdat" and parent is None and start > payload:
                media = True
            elif kind == b"mvhd" and parent == b"moov":
                if duration:
                    raise ProviderError(_INVALID)
                duration = _movie_time(stream, payload, start)
            elif kind == b"hdlr" and parent == b"mdia":
                if _read(stream, payload + 8, 4, start) == b"vide":
                    video = True
    if not duration or not video or not media:
        raise ProviderError(_INVALID)
    return duration


def recording(path: Path) -> dict:
    """Return no paths, audio or frames. Container timing does not certify playback."""
    try:
        if path.suffix.lower() not in {".mp4", ".mov"} or not path.is_file():
            raise ProviderError(_INVALID)
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= _MAX_BYTES:
                raise ProviderError(_INVALID)
            duration = _duration(stream, info.st_size)
            stream.seek(0)
            digest = hashlib.sha256()
            remaining = info.st_size
            while remaining:
                chunk = stream.read(min(remaining, 1024**2))
                if not chunk:
                    raise ProviderError(_INVALID)
                digest.update(chunk)
                remaining -= len(chunk)
            final = os.fstat(stream.fileno())
            if info.st_size != final.st_size or info.st_mtime_ns != final.st_mtime_ns:
                raise ProviderError(_INVALID)
    except (OSError, ValueError):
        raise ProviderError(_INVALID) from None
    return {"sha256": digest.hexdigest(), "duration_ms": duration}
