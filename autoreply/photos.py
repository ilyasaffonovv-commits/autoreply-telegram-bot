from __future__ import annotations

import json
import re
from typing import Any, Callable
from urllib.parse import quote

from .httputil import http_bytes
from .media import reencode_jpeg

NSFW_RE = re.compile(
    r"("
    r"\b(dick|penis|porn|xxx|nude|nudes|boob|tits?|pussy|vagina|cock|nsfw|hentai|onlyfans)\b|"
    r"член|хуй|пизд|сиськ|титьк|гол(ая|ое|ый)|интим|эротик|секс|нюдс|пошл"
    r")",
    re.IGNORECASE,
)
NEED_PHOTO_RE = re.compile(
    r"("
    r"скинь (фот|фото|пикч|картинк|изображен)|"
    r"покажи (фот|как выглядит|город|тачк|машин|природ)|"
    r"найди (фот|фото|картинк|пикч)|"
    r"фотку |фоточку |картинку "
    r")",
    re.IGNORECASE,
)
STRIP_RE = re.compile(
    r"^(скинь|покажи|найди|глянь)\s+(фотку|фото|пикчу|картинку|как выглядит)?\s*",
    re.I,
)


def is_nsfw_query(text: str) -> bool:
    return bool(NSFW_RE.search(text or ""))


def needs_photo(text: str) -> bool:
    blob = (text or "").strip()
    if not blob or is_nsfw_query(blob):
        return False
    return bool(NEED_PHOTO_RE.search(blob))


def photo_query(text: str) -> str:
    q = STRIP_RE.sub("", (text or "").strip())
    q = re.sub(r"[?!.,]+$", "", q).strip()
    return (q or "landscape")[:80]


def search_stock_photo(
    query: str,
    getter: Callable[..., bytes] | None = None,
) -> dict[str, Any] | None:
    if is_nsfw_query(query):
        return None
    q = photo_query(query)
    fetch = getter or (lambda u, **kw: http_bytes(u, timeout=8, retries=1))
    api = (
        "https://commons.wikimedia.org/w/api.php?action=query&format=json"
        "&generator=search&gsrnamespace=6&gsrlimit=8&prop=imageinfo"
        "&iiprop=url|mime|size&iiurlwidth=1024&gsrsearch=" + quote(q)
    )
    try:
        data = json.loads(fetch(api).decode("utf-8", errors="replace") or "{}")
    except Exception:
        return None
    pages = ((data.get("query") or {}).get("pages") or {})
    if not isinstance(pages, dict):
        return None
    for page in pages.values():
        if not isinstance(page, dict):
            continue
        infos = page.get("imageinfo") or []
        if not infos or not isinstance(infos[0], dict):
            continue
        info = infos[0]
        mime = str(info.get("mime") or "")
        url = str(info.get("thumburl") or info.get("url") or "")
        if mime not in {"image/jpeg", "image/png", "image/webp"} or not url.startswith("http"):
            continue
        try:
            raw = fetch(url)
        except Exception:
            continue
        jpg = reencode_jpeg(raw) if raw else b""
        if jpg and 80 < len(jpg) < 900_000:
            return {"bytes": jpg, "mime": "image/jpeg", "query": q}
    return None
