from __future__ import annotations

import re

SECRET_RE = re.compile(
    r"("
    r"\d{8,}:[A-Za-z0-9_-]{20,}"
    r"|xai-[A-Za-z0-9_-]{20,}"
    r"|sk-[A-Za-z0-9_-]{20,}"
    r")"
)


def redact(text: str) -> str:
    return SECRET_RE.sub("[redacted]", text or "")
