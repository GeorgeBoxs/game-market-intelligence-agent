"""Use generated clips only. No external files or network access are required."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from chartharbor import media
from chartharbor.models import ProviderError

try:
    import cv2 as cv
    import numpy as np
except ImportError:
    cv = None


class MediaTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "private-clip.mp4"

    def test_rejects_non_video_sources_and_redacts_paths(self):
        self.path.write_bytes(b"#EXTM3U\nhttps://example.invalid/video.mp4")
        for path in (self.path, Path("https://example.invalid/private.mp4"), self.path.parent):
            with self.subTest(path=path), self.assertRaises(ProviderError) as error:
                media.analyze(path)
            self.assertNotIn(str(path), str(error.exception))
        with patch.object(media, "_MAX_BYTES", 1), self.assertRaises(ProviderError):
            media.analyze(self.path)

    def test_missing_extra(self):
        self.path.write_bytes(b"\x00\x00\x00\x10ftypmp42\x00\x00\x00\x00")
        with (
            patch.dict("sys.modules", {"cv2": None}),
            self.assertRaisesRegex(ProviderError, r"chartharbor\[media\]"),
        ):
            media.analyze(self.path)

    def test_similarity_without_decoder(self):
        frame = {"time": 0.0, "hash": "0000000000000000", "rgb": [255, 0, 0]}
        clip = {"frames": [frame]}
        self.assertEqual(media.similarity(clip, clip), 1.0)
        self.assertEqual(media.similarity(clip, {"frames": []}), 0.0)
        self.assertEqual(media.similarity(clip, {"frames": [frame, frame]}), 0.5)
        blue = {"frames": [{**frame, "rgb": [0, 0, 255]}]}
        self.assertEqual(media.similarity(clip, blue), 0.0)
        near = {"frames": [{**frame, "hash": "0000000000000002", "rgb": [254, 1, 0]}]}
        self.assertGreater(media.similarity(clip, near), 0.9)
        self.assertEqual(media.similarity(clip, near), media.similarity(near, clip))

    @unittest.skipIf(cv is None, "Install the media extra to exercise video decoding")
    def test_synthetic_clip_sampling_cuts_digest_and_bounds(self):
        writer = cv.VideoWriter(str(self.path), cv.VideoWriter_fourcc(*"mp4v"), 8, (64, 96))
        self.assertTrue(writer.isOpened())
        try:
            for index in range(40):
                writer.write(np.full((96, 64, 3), 255 if index >= 16 else 0, dtype=np.uint8))
        finally:
            writer.release()

        result = media.analyze(self.path)
        self.assertEqual(result["sha256"], hashlib.sha256(self.path.read_bytes()).hexdigest())
        self.assertEqual((result["width"], result["height"], result["duration"]), (64, 96, 5))
        self.assertEqual(result["cuts"], [2.0])
        self.assertEqual(
            [frame["time"] for frame in result["frames"]],
            [i / 4 for i in range(12)] + [3.0, 4.0],
        )
        self.assertNotIn(self.path.name, json.dumps(result))
        self.assertEqual(media.similarity(result, media.analyze(self.path)), 1.0)
        with patch.object(media, "_MAX_SECONDS", 4), self.assertRaises(ProviderError):
            media.analyze(self.path)
