from __future__ import annotations

import re

from .business import has_male_address, is_bad_reply, is_leak_reply, strip_male_address, strip_female_you

REPEAT_WORDS = ("бро", "бля", "блять", "сука", "короче", "ахах", "понял")
SWEAR_RE = re.compile(r"(?i)\b(бля+|блять|сука|нахуй|пизд\w*)\b")
AI_HABIT_RE = re.compile(
    r"(?i)^(конечно[,!]?\s+|разумеется[,!]?\s+|с удовольствием[,!]?\s+|"
    r"рад(а)? помочь[,!]?\s+|чем могу помочь[:\s]+|"
    r"как (языковая )?модель|как ии\b|я искусственн)"
)
POLITE_RE = re.compile(
    r"(?i)("
    r"будьте добры|разрешите уточнить|прошу прощения за беспокойство|остаюсь на связи|"
    r"по-своему|классный день|давай лучше|что-то случилось|"
    r"просто так или есть план|вс[её] в норме|если серьезно|бродяга"
    r")"
)
CYR_RE = re.compile(r"[а-яёА-ЯЁ]")
LAT_WORD_RE = re.compile(r"[A-Za-z]{4,}")
EMOJI_RUN_RE = re.compile(r"([\U0001F300-\U0001FAFF]){3,}")
REWRITE_CRITIC = (
    "Перепиши короче, как живой человек в личке. "
    "Не повторяй слова бро/бля/короче/понял если они уже были. "
    "Без канцелярита и без ассистента. Одна фраза, максимум две. "
    "По-русски, как в личке, не на английском."
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


OPENERS = ("ну ", "ахах", "ща ", "лол ", "блин ")


def repeated_opener(draft: str, recent: list[str] | None) -> str:
    head = _norm(draft).lower()
    for o in OPENERS:
        if not head.startswith(o.strip()) and not head.startswith(o):
            continue
        hits = 0
        for r in (recent or [])[-3:]:
            h = _norm(r).lower()
            if h.startswith(o) or h.startswith(o.strip()):
                hits += 1
        if hits:
            return o.strip()
    return ""


def banned_repeats(recent: list[str] | None) -> set[str]:
    blob = " ".join(recent or []).lower()
    return {w for w in REPEAT_WORDS if w in blob}


def critic_issues(
    draft: str,
    *,
    gender: str = "unknown",
    register: str = "street",
    recent: list[str] | None = None,
    incoming: str = "",
) -> list[str]:
    text = draft or ""
    issues: list[str] = []
    if len(text) > 220:
        issues.append("long")
    if gender == "female" or register in {"soft", "close", "family"}:
        if has_male_address(text):
            issues.append("bro")
    if register == "family" and SWEAR_RE.search(text):
        issues.append("swear")
    if is_bad_reply(text) or is_leak_reply(text) or AI_HABIT_RE.search(text) or POLITE_RE.search(text):
        issues.append("ai")
    if len(text) > 8 and LAT_WORD_RE.search(text) and not CYR_RE.search(text):
        issues.append("english")
    if recent:
        last = _norm(recent[-1]).lower()
        if last and last == _norm(text).lower():
            issues.append("clone")
    if incoming and _norm(text).lower() == _norm(incoming).lower() and len(text) > 6:
        issues.append("echo")
    for word in banned_repeats(recent):
        if re.search(rf"(?i)\b{re.escape(word)}\b", text):
            issues.append(f"repeat:{word}")
    return issues


def _polish_line(text: str, *, gender: str, register: str, recent: list[str] | None) -> str:
    text = _norm(text)
    text = AI_HABIT_RE.sub("", text)
    text = POLITE_RE.sub("", text)
    text = EMOJI_RUN_RE.sub(r"\1", text)
    if gender == "female" or register in {"soft", "close", "family"}:
        text = strip_male_address(text)
    # Мат не вырезаем: в живой истории владелец матерится с девушками и близкими как со всеми (11-18% реплик).
    # Убираем только в семейном режиме (родители), где в истории мата нет.
    if register == "family":
        text = SWEAR_RE.sub("", text)
    if gender == "male":
        text = strip_female_you(text)
    banned = banned_repeats(recent)
    if register in {"soft", "close", "family"}:
        banned.add("бро")
    if register == "family":
        banned.update({"бля", "блять"})
    for word in banned:
        text = re.sub(rf"(?i)\b{re.escape(word)}\b[,!.]?", " ", text)
    return _norm(re.sub(r"\s+([,.!?])", r"\1", text))


def polish_draft(
    draft: str,
    *,
    gender: str = "unknown",
    register: str = "street",
    recent: list[str] | None = None,
    allow_long: bool = False,
    name: str = "",
) -> str:
    lines = [ln.strip() for ln in (draft or "").splitlines() if ln.strip()] or [_norm(draft)]
    out = [_polish_line(ln, gender=gender, register=register, recent=recent) for ln in lines]
    text = "\n".join(x for x in out if x)
    token = (name or "").strip().split()[0] if name else ""
    if token and len(token) >= 3:
        text = re.sub(rf"(?i)^{re.escape(token)}[,!\.\s]+", "", text, count=1).strip()
    if register != "family" and "\n" not in text and text.endswith(".") and not text.endswith("..") and len(text) < 90:
        text = text[:-1]
    if not allow_long and len(text) > 220:
        first = text.splitlines()[0] if text else ""
        cut = re.split(r"(?<=[.!?])\s+", first)[0]
        text = cut[:220].rsplit(" ", 1)[0] if len(cut) > 220 else cut
    return text.strip()


def _uniq(lines: list[str], limit: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for line in lines:
        key = _norm(line).lower()
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(_norm(line)[:140])
        if len(out) >= limit:
            break
    return out


def rating_block(goods: list[str], bads: list[str]) -> str:
    goods = _uniq(goods, 3)
    bads = _uniq(bads, 3)
    parts: list[str] = []
    if goods:
        parts.append("Так владелец отметил /good — ориентир:")
        parts.extend(f"- {g}" for g in goods)
    if bads:
        parts.append("Так НЕ писать, владелец нажал /bad:")
        parts.extend(f"- {b}" for b in bads)
    return "\n".join(parts)
