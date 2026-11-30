from __future__ import annotations

import os
from pathlib import Path


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def take_lock(path: Path, alive=pid_alive) -> str:
    path = Path(path)
    if path.exists():
        try:
            old = int((path.read_text(encoding="utf-8") or "0").strip() or 0)
        except Exception:
            old = 0
        if old and alive(old) and old != os.getpid():
            return "busy"
        try:
            path.unlink()
        except Exception:
            pass
        path.write_text(str(os.getpid()), encoding="utf-8")
        return "stale_cleared"
    path.write_text(str(os.getpid()), encoding="utf-8")
    return "ok"
