from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from autoreply.media import extract_audio_wav, extract_video_jpegs, reencode_jpeg, which_ffmpeg


class MediaPipelineTests(unittest.TestCase):
    def test_ffmpeg_frames_not_just_one_color_stub(self):
        ffmpeg = which_ffmpeg()
        if not ffmpeg:
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "clip.mp4"
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:s=160x120:d=3",
                    "-y",
                    str(src),
                ],
                check=True,
                timeout=20,
            )
            raw = src.read_bytes()
            frames = extract_video_jpegs(raw, suffix=".mp4", count=2)
            self.assertGreaterEqual(len(frames), 1)
            self.assertGreater(len(frames[0]), 32)
            wav = extract_audio_wav(raw, suffix=".mp4")
            self.assertIsInstance(wav, (bytes, bytearray))

    def test_unicode_filename_and_short_clip(self):
        ffmpeg = which_ffmpeg()
        if not ffmpeg:
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "ролик 1.mp4"
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=green:s=64x64:d=1.2",
                    "-y",
                    str(src),
                ],
                check=True,
                timeout=20,
            )
            frames = extract_video_jpegs(src.read_bytes(), suffix=".mp4", count=2)
            self.assertGreaterEqual(len(frames), 1)

    def test_portrait_and_corrupt(self):
        ffmpeg = which_ffmpeg()
        if not ffmpeg:
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "p.mp4"
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=blue:s=72x128:d=1.5",
                    "-y",
                    str(src),
                ],
                check=True,
                timeout=20,
            )
            frames = extract_video_jpegs(src.read_bytes(), suffix=".mp4", count=3)
            self.assertGreaterEqual(len(frames), 1)
            self.assertEqual(extract_video_jpegs(b"not a video", suffix=".mp4"), [])
            self.assertEqual(extract_audio_wav(b"xxxx", suffix=".mp4"), b"")

    def test_video_with_audio_track(self):
        ffmpeg = which_ffmpeg()
        if not ffmpeg:
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "av.mp4"
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black:s=64x64:d=1",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=440:duration=1",
                    "-shortest",
                    "-y",
                    str(src),
                ],
                check=True,
                timeout=20,
            )
            wav = extract_audio_wav(src.read_bytes(), suffix=".mp4")
            self.assertGreater(len(wav), 100)

    def test_truncated_jpeg_reencoded_or_dropped(self):
        ffmpeg = which_ffmpeg()
        if not ffmpeg:
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "ok.jpg"
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=red:s=80x80:d=1",
                    "-frames:v",
                    "1",
                    "-y",
                    str(src),
                ],
                check=True,
                timeout=15,
            )
            raw = src.read_bytes()
            truncated = raw[:-12]
            fixed = reencode_jpeg(truncated)
            self.assertTrue(not fixed or (fixed[:2] == b"\xff\xd8" and b"\xff\xd9" in fixed[-8:]))
            self.assertEqual(reencode_jpeg(b"nope"), b"")
