"""Runs in PublicAssistant's venv (it has faster-whisper): argv = model dir, audio file. Prints the transcript to stdout."""
import sys


def main() -> int:
    if len(sys.argv) < 3:
        return 2
    from faster_whisper import WhisperModel

    model = WhisperModel(sys.argv[1], device="cpu", compute_type="int8", cpu_threads=4)
    segments, _info = model.transcribe(sys.argv[2], language="ru", vad_filter=True, beam_size=1)
    sys.stdout.write(" ".join(s.text.strip() for s in segments).strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
