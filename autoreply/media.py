from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path


def which_ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def which_whisper() -> list[str] | None:
    for name in ("whisper-ctranslate2", "whisper", "faster-whisper"):
        path = shutil.which(name)
        if path:
            return [path]
    return None


# The sibling PublicAssistant already has faster-whisper and the "small" model; reuse them instead of installing a second copy.
_ASSISTANT_DIR = Path(__file__).resolve().parents[2] / "PublicAssistant"
_ASSISTANT_PY = _ASSISTANT_DIR / "venv" / "Scripts" / "python.exe"
_ASSISTANT_MODEL = _ASSISTANT_DIR / "models" / "whisper" / "small"
_STT_HELPER = Path(__file__).resolve().parent / "stt_helper.py"


def assistant_whisper() -> list[str] | None:
    if _ASSISTANT_PY.is_file() and (_ASSISTANT_MODEL / "model.bin").is_file() and _STT_HELPER.is_file():
        return [str(_ASSISTANT_PY), "-X", "utf8", "-I", str(_STT_HELPER), str(_ASSISTANT_MODEL)]
    return None


def has_local_stt() -> bool:
    return bool(which_whisper() or assistant_whisper())


def is_jpeg(raw: bytes) -> bool:
    return bool(raw) and raw[:2] == b"\xff\xd8" and b"\xff\xd9" in raw[-8:]


def reencode_jpeg(raw: bytes, max_w: int = 1024) -> bytes:
    if not raw or len(raw) < 24:
        return b""
    ffmpeg = which_ffmpeg()
    if ffmpeg:
        with tempfile.TemporaryDirectory(prefix="autoreply-img-") as tmp:
            src = Path(tmp) / "in.bin"
            dst = Path(tmp) / "out.jpg"
            src.write_bytes(raw)
            try:
                subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-i",
                        str(src),
                        "-vf",
                        f"scale='min({max_w},iw)':-2",
                        "-frames:v",
                        "1",
                        "-q:v",
                        "5",
                        "-y",
                        str(dst),
                    ],
                    check=False,
                    timeout=15,
                    capture_output=True,
                )
            except Exception:
                pass
            if dst.is_file():
                data = dst.read_bytes()
                if is_jpeg(data) and 64 < len(data) < 900_000:
                    return data
    if is_jpeg(raw) and len(raw) < 900_000:
        return raw
    return b""


def extract_video_jpegs(raw: bytes, suffix: str = ".mp4", count: int = 3) -> list[bytes]:
    ffmpeg = which_ffmpeg()
    if not ffmpeg or not raw or len(raw) < 64:
        return []
    suffix = suffix if suffix.startswith(".") else f".{suffix}"
    frames: list[bytes] = []
    with tempfile.TemporaryDirectory(prefix="autoreply-vid-") as tmp:
        src = Path(tmp) / f"in{suffix}"
        src.write_bytes(raw)
        pattern = str(Path(tmp) / "f-%02d.jpg")
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(src),
                    "-vf",
                    "fps=1,scale='min(480,iw)':-2",
                    "-frames:v",
                    str(count),
                    "-q:v",
                    "6",
                    pattern,
                ],
                check=False,
                timeout=25,
                capture_output=True,
            )
        except Exception:
            return []
        for path in sorted(Path(tmp).glob("f-*.jpg")):
            data = path.read_bytes()
            if len(data) > 32:
                frames.append(data)
            if len(frames) >= count:
                break
        if frames:
            return frames
        still = Path(tmp) / "still.jpg"
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-ss",
                    "0.4",
                    "-i",
                    str(src),
                    "-frames:v",
                    "1",
                    "-q:v",
                    "6",
                    str(still),
                ],
                check=False,
                timeout=15,
                capture_output=True,
            )
        except Exception:
            return []
        if still.is_file():
            data = still.read_bytes()
            if len(data) > 32:
                return [data]
    return []


def extract_audio_wav(raw: bytes, suffix: str = ".mp4") -> bytes:
    ffmpeg = which_ffmpeg()
    if not ffmpeg or not raw or len(raw) < 32:
        return b""
    suffix = suffix if suffix.startswith(".") else f".{suffix}"
    with tempfile.TemporaryDirectory(prefix="autoreply-aud-") as tmp:
        src = Path(tmp) / f"in{suffix}"
        dst = Path(tmp) / "out.wav"
        src.write_bytes(raw)
        try:
            subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-i",
                    str(src),
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-y",
                    str(dst),
                ],
                check=False,
                timeout=20,
                capture_output=True,
            )
        except Exception:
            return b""
        if dst.is_file():
            data = dst.read_bytes()
            return data if len(data) > 64 else b""
    return b""


def transcribe_local(raw: bytes, filename: str = "voice.ogg") -> str:
    cmd = which_whisper()
    shared = assistant_whisper() if not cmd else None
    if not (cmd or shared) or not raw:
        return ""
    ffmpeg = which_ffmpeg()
    with tempfile.TemporaryDirectory(prefix="autoreply-stt-") as tmp:
        src = Path(tmp) / (filename or "voice.ogg")
        wav = Path(tmp) / "a.wav"
        src.write_bytes(raw)
        audio = src
        if ffmpeg:
            try:
                subprocess.run(
                    [
                        ffmpeg,
                        "-hide_banner",
                        "-loglevel",
                        "error",
                        "-i",
                        str(src),
                        "-ac",
                        "1",
                        "-ar",
                        "16000",
                        "-y",
                        str(wav),
                    ],
                    check=False,
                    timeout=20,
                    capture_output=True,
                )
            except Exception:
                wav = src
            if wav.is_file() and wav.stat().st_size > 64:
                audio = wav
        if shared:
            try:
                done = subprocess.run(
                    [*shared, str(audio)], check=False, timeout=120, capture_output=True, text=True, encoding="utf-8"
                )
            except Exception:
                return ""
            return (done.stdout or "").strip()[:500]
        try:
            proc = subprocess.run(
                [*cmd, str(audio), "--language", "ru", "--output_format", "txt", "--output_dir", tmp],
                check=False,
                timeout=60,
                capture_output=True,
                text=True,
            )
        except Exception:
            return ""
        for path in Path(tmp).glob("*.txt"):
            text = path.read_text(encoding="utf-8", errors="replace").strip()
            if text:
                return text[:500]
        out = (proc.stdout or "").strip()
        return out[:500] if out else ""
