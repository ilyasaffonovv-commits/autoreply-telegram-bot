# -*- coding: utf-8 -*-
"""Double-click launcher. Shows the error if bot.py crashes."""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def main() -> int:
    try:
        from bot import main as bot_main
        return int(bot_main() or 0)
    except Exception:
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    code = main()
    if sys.platform == "win32":
        try:
            input("\nНажми Enter чтобы закрыть...")
        except Exception:
            pass
    raise SystemExit(code)
