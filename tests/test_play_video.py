"""Metadata-only fixtures built in memory, without a media player or sample footage."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chartharbor import play_video
from chartharbor.models import ProviderError


def box(tag, data, *, wide=False):
    if wide:
        return (1).to_bytes(4, "big") + tag + (16 + len(data)).to_bytes(8, "big") + data
    return (8 + len(data)).to_bytes(4, "big") + tag + data


def timing(ticks=600_123, scale=1000, version=0):
    width = 8 if version else 4
    head = bytes([version]) + bytes(3 + 2 * width)
    return box(b"mvhd", head + scale.to_bytes(4, "big") + ticks.to_bytes(width, "big") + bytes(80))


def track(handler=b"vide"):
    return box(b"trak", box(b"mdia", box(b"hdlr", bytes(8) + handler + bytes(12))))


FILE_TYPE = box(b"ftyp", b"isom" + bytes(4))
DATA = box(b"mdat", b"sample")
MOVIE = box(b"moov", timing() + track())


class RecordingTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "private.mp4"

    def test_hash_and_time_only_long_recording(self):
        data = FILE_TYPE + DATA + MOVIE
        self.path.write_bytes(data)
        self.assertEqual(
            play_video.recording(self.path),
            {"duration_ms": 600_123, "sha256": hashlib.sha256(data).hexdigest()},
        )

    def test_wide_movie_version_one_multiple_tracks_and_final_mdat(self):
        movie = box(b"moov", timing(23, 3, 1) + track(b"soun") + track(), wide=True)
        path = self.path.with_suffix(".MOV")
        path.write_bytes(FILE_TYPE + movie + bytes(4) + b"mdat" + b"sample")
        self.assertEqual(play_video.recording(path)["duration_ms"], 7667)

    def test_boundary_and_invalid_timing(self):
        self.path.write_bytes(DATA + box(b"moov", timing(7_200_000) + track()))
        self.assertEqual(play_video.recording(self.path)["duration_ms"], 7_200_000)
        for header in [
            timing(7_200_001),
            timing(0),
            timing(scale=0),
            timing(version=2),
            timing(2**32 - 1, 1_000_000),
            timing() + timing(),
            box(b"mvhd", bytes(19)),
        ]:
            self.path.write_bytes(FILE_TYPE + box(b"moov", header + track()) + DATA)
            with self.assertRaises(ProviderError):
                play_video.recording(self.path)

    def test_invalid_structure(self):
        for data in [
            b"#EXTM3U\nhttps://example.org",
            FILE_TYPE + MOVIE,
            FILE_TYPE + MOVIE + box(b"mdat", b""),
            FILE_TYPE + DATA + box(b"moov", timing() + track(b"soun")),
            FILE_TYPE + DATA + box(b"moov", timing() + box(b"hdlr", bytes(8) + b"vide")),
            FILE_TYPE + DATA + MOVIE + MOVIE,
            FILE_TYPE + DATA + MOVIE[:-1],
            FILE_TYPE + DATA + MOVIE + bytes(3),
            FILE_TYPE + DATA + MOVIE + (7).to_bytes(4, "big") + b"free",
            FILE_TYPE + DATA + MOVIE + (1).to_bytes(4, "big") + b"free" + bytes(8),
            FILE_TYPE + DATA + box(b"moov", timing() + track()[:-1]),
        ]:
            self.path.write_bytes(data)
            with self.assertRaises(ProviderError):
                play_video.recording(self.path)

    def test_bounded_reads_and_private_errors(self):
        with self.assertRaises(ProviderError) as caught:
            play_video.recording(self.path)
        self.assertNotIn(str(self.path), str(caught.exception))
        self.path.write_bytes(FILE_TYPE + MOVIE + DATA)
        for limit in ["_MAX_BYTES", "_MAX_BOXES"]:
            with patch.object(play_video, limit, 2), self.assertRaises(ProviderError):
                play_video.recording(self.path)
        path = self.path.with_suffix(".txt")
        path.write_bytes(FILE_TYPE + MOVIE + DATA)
        with self.assertRaises(ProviderError):
            play_video.recording(path)
