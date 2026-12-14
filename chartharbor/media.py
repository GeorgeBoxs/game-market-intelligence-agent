"""Local visual signatures for short, authorized ad clips. No media leaves the machine."""

import hashlib
import math
from pathlib import Path

from .models import ProviderError

_MAX_BYTES = 256 * 1024 * 1024
_MAX_SECONDS = 180
_MAX_FRAMES = 10_800
_INVALID = "Use a readable local MP4 or MOV video up to 256 MiB."
_LIMIT = "Clip exceeds the analysis limits of 180 seconds, 10,800 frames or 4K."


def _digest(path: Path) -> str:
    # Reject playlists and other inputs that a general-purpose decoder might follow.
    if path.suffix.lower() not in {".mp4", ".mov"} or not path.is_file():
        raise ProviderError(_INVALID)
    if path.stat().st_size > _MAX_BYTES:
        raise ProviderError(_INVALID)
    with path.open("rb") as stream:
        header = stream.read(12)
        if len(header) != 12 or header[4:8] != b"ftyp" or int.from_bytes(header[:4], "big") < 12:
            raise ProviderError(_INVALID)
        stream.seek(0)
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _signature(cv, np, thumbnail, timestamp: float) -> dict:
    # Use low frequencies for resilience to recompression, excluding mean brightness.
    gray = cv.cvtColor(thumbnail, cv.COLOR_BGR2GRAY)
    frequencies = cv.dct(gray.astype(np.float32))[:8, :8].flatten()[1:]
    bits = np.packbits(frequencies > np.median(frequencies))
    # Flat colors share the same spatial signature. Keep their channel means too.
    rgb = [round(channel) for channel in cv.mean(thumbnail)[:3][::-1]]
    return {"time": round(timestamp, 3), "hash": bits.tobytes().hex(), "rgb": rgb}


def _decode(cv, np, capture) -> dict:
    if not capture.isOpened():
        raise ProviderError(_INVALID)
    fps = capture.get(cv.CAP_PROP_FPS)
    count = int(capture.get(cv.CAP_PROP_FRAME_COUNT))
    width = int(capture.get(cv.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv.CAP_PROP_FRAME_HEIGHT))
    if not math.isfinite(fps) or fps <= 0 or min(width, height, count) < 1:
        raise ProviderError(_INVALID)
    if (
        count > _MAX_FRAMES
        or count / fps > _MAX_SECONDS
        or max(width, height) > 4096
        or width * height > 4096 * 2160
    ):
        raise ProviderError(_LIMIT)

    frames, cuts = [], []
    previous = None
    target = 0.0
    decoded = 0
    while True:
        ok, image = capture.read()
        if not ok:
            break
        timestamp = decoded / fps
        if decoded >= _MAX_FRAMES or timestamp >= _MAX_SECONDS:
            raise ProviderError(_LIMIT)
        decoded += 1
        thumbnail = cv.resize(image, (32, 32), interpolation=cv.INTER_LINEAR)
        if previous is not None:
            change = cv.mean(cv.absdiff(previous, thumbnail))[:3]
            if sum(change) / 3 >= 45 and (not cuts or timestamp - cuts[-1] >= 0.15):
                cuts.append(round(timestamp, 3))
        previous = thumbnail
        if timestamp >= target:
            # Area averaging reduces aliasing when two exports use different resolutions.
            sample = cv.resize(image, (32, 32), interpolation=cv.INTER_AREA)
            frames.append(_signature(cv, np, sample, timestamp))
            while target <= timestamp:
                target += 0.25 if target < 3 else 1.0
    if not decoded or decoded < count - 1:
        raise ProviderError("Could not decode the complete clip.")
    return {
        "width": width,
        "height": height,
        "duration": round(decoded / fps, 3),
        "frames": frames,
        "cuts": cuts,
    }


def analyze(path: Path) -> dict:
    """Return a path-free summary. Times in seconds use the average video frame rate."""
    try:
        local = path.resolve(strict=True)
        sha256 = _digest(local)
    except (OSError, RuntimeError, ValueError):
        raise ProviderError(_INVALID) from None
    try:
        import cv2 as cv
        import numpy as np
    except (ImportError, OSError):
        raise ProviderError("Install chartharbor[media] to analyze clips locally.") from None

    try:
        capture = cv.VideoCapture(str(local), cv.CAP_FFMPEG)
        try:
            return {"sha256": sha256, **_decode(cv, np, capture)}
        finally:
            capture.release()
    except (cv.error, OverflowError, ValueError):
        raise ProviderError(_INVALID) from None


def similarity(left: dict, right: dict) -> float:
    """Compare aligned visual samples on a 0–1 scale, penalizing unmatched footage."""
    a, b = left["frames"], right["frames"]
    if not a or not b:
        return 0.0
    total = 0.0
    for first, second in zip(a, b, strict=False):
        hamming = (int(first["hash"], 16) ^ int(second["hash"], 16)).bit_count()
        delta = max(abs(x - y) for x, y in zip(first["rgb"], second["rgb"], strict=True))
        total += max(0.0, 1 - hamming / 32 - delta / 255)
    return round(total / max(len(a), len(b)), 4)
