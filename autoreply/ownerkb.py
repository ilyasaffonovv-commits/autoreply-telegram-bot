"""Owner-only lookup over the private facts file.

private/ФАКТЫ_ОБО_МНЕ.md (gitignored) holds everything the owner wants to be able to ask his own bot about:
address, accounts, family, gear. It is answered by plain keyword matching on this PC: no LLM, no network.
Nothing in the reply pipeline for contacts, the twin or the prompts imports this module; the only caller that
may show the file is CommandRouter, and only in the owner's private chat with the bot."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

KB_RELATIVE = Path("private") / "ФАКТЫ_ОБО_МНЕ.md"
MAX_REPLY = 3500  # Telegram allows 4096; leave room for the header
MAX_LINES = 14

STOPWORDS = frozenset(
    "я ты мы вы он она оно мне меня мной мой моя моё мое мои моих моего моей мою моим мы нас нам "
    "это этот эта эти то так как что кто где когда какой какая какие какое каком каких сколько чей почему зачем "
    "и а но или да нет не ни же бы ли в во на с со по от до за из у к о об обо про для при над под без "
    "есть был была были будет скажи напомни расскажи подскажи покажи дай знаешь помнишь знаю надо нужно "
    "ещё еще там тут вот ну такое такой такая такие значит означает называется сделай сделать "
    "привет здорово хай ку здравствуй здравствуйте добрый день вечер утро ночи спасибо пожалуйста "
    "почти очень можно нельзя".split()
)

# query word -> words that stand for the same thing in the file
SYNONYMS: dict[str, tuple[str, ...]] = {
    "адрес": ("живешь", "индекс", "ул"),
    "улица": ("ул",),
    "дом": ("живешь", "ул"),
    "живу": ("живешь",),
    "город": ("алматы", "живешь"),
    "прописка": ("живешь", "ул"),
    "почта": ("gmail",),
    "мейл": ("почта", "gmail"),
    "емейл": ("почта", "gmail"),
    "email": ("почта", "gmail"),
    "mail": ("почта", "gmail"),
    "гмейл": ("почта", "gmail"),
    "телеграм": ("telegram", "username", "id"),
    "тг": ("telegram", "username", "id"),
    "ник": ("telegram", "username", "instagram"),
    "юзернейм": ("username", "telegram"),
    "айди": ("id", "telegram"),
    "инста": ("instagram",),
    "инстаграм": ("instagram",),
    "ютуб": ("youtube", "yourbrand"),
    "канал": ("youtube", "yourbrand"),
    "гитхаб": ("github",),
    "стим": ("steam",),
    "мать": ("мама",),
    "папа": ("батя",),
    "отец": ("батя",),
    "родители": ("мама", "батя"),
    "девушка": ("девушки",),
    "возраст": ("родился", "года", "овен"),
    "лет": ("родился", "года", "овен"),
    "родился": ("года", "овен"),
    "зодиак": ("овен",),
    "рождения": ("родился", "овен", "года"),
    "днюха": ("родился", "овен", "года"),
    "вес": ("рост",),
    "ноут": ("ноутбук", "железо"),
    "компьютер": ("ноутбук", "железо"),
    "комп": ("ноутбук", "железо"),
    "пк": ("ноутбук", "железо"),
    "видеокарта": ("ноутбук", "железо", "rtx"),
    "видюха": ("ноутбук", "железо", "rtx"),
    "занимаюсь": ("работа", "проекты", "съемками"),
    "занимаешься": ("работа", "проекты", "съемками"),
    "делаю": ("работа", "проекты"),
    "делаешь": ("работа", "проекты"),
    "профессия": ("работа", "проекты"),
    "кем": ("работа", "проекты"),
    "деньги": ("работа", "деньги"),
    "зарплата": ("работа", "деньги"),
    "заработок": ("работа", "деньги"),
    "клиенты": ("работа", "сайты"),
    "dota": ("дота", "mmr"),
    "дота": ("dota", "mmr"),
    "ммр": ("mmr",),
    "игры": ("дота", "minecraft", "cs2", "gta"),
    "майнкрафт": ("minecraft",),
    "учеба": ("учился", "учишься"),
    "учусь": ("учился", "учишься"),
    "универ": ("учился", "учишься"),
    "вуз": ("учился", "учишься"),
    "колледж": ("учился", "учишься"),
    "школа": ("учился", "учишься"),
}

# the file holds none of these on purpose (they live only in the vault); say so instead of searching
SECRET_PREFIXES = ("парол", "токен", "секрет", "резервн")
SECRET_WORDS = frozenset({"ключ", "ключи", "ключа", "ключей", "2fa", "api", "апи"})
SECRET_REPLY = (
    "Паролей, кодов 2FA, токенов и ключей в этом файле нет, они лежат только в хранилище на ПК. "
    "Отсюда я их не достаю."
)


@dataclass(frozen=True)
class Section:
    number: int | None
    title: str
    lines: tuple[str, ...]


def _tokens(text: str) -> list[str]:
    return re.findall(r"[0-9a-zа-я]+", text.lower().replace("ё", "е"))


def _words(text: str) -> list[str]:
    """Meaningful words only: the same filter for the question and for the file, so filler never matches."""
    return [t for t in _tokens(text) if t not in STOPWORDS and len(t) > 1]


def _same(q: str, d: str) -> bool:
    """Same word allowing endings: 'почту'~'почта', 'живу'~'живёшь'. Short words must match exactly."""
    if q == d:
        return True
    if len(q) <= 3 or len(d) <= 3:
        return False
    common = 0
    for a, b in zip(q, d):
        if a != b:
            break
        common += 1
    shorter = min(len(q), len(d))
    return common >= (shorter - 1 if shorter <= 5 else max(5, shorter - 2))


def _clean(line: str) -> str:
    line = line.strip()
    if line.startswith("- "):
        line = line[2:]
    return line.replace("**", "").replace("`", "").strip()


def parse(text: str) -> list[Section]:
    sections: list[Section] = []
    number: int | None = None
    title: str | None = None
    lines: list[str] = []

    def flush() -> None:
        if title is not None and lines:
            sections.append(Section(number, title, tuple(lines)))

    for raw in text.splitlines():
        head = re.match(r"^##\s+(?:(\d+)\.\s*)?(.+?)\s*$", raw)
        if head:
            flush()
            number = int(head.group(1)) if head.group(1) else None
            title = head.group(2)
            lines = []
            continue
        if title is None or raw.strip() in {"", "---"} or raw.startswith("#"):
            continue  # the preamble before the first "##" is rules for humans, not facts
        lines.append(_clean(raw))
    flush()
    return sections


def load(path: Path) -> list[Section]:
    try:
        return parse(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return []


def _head(sec: Section) -> str:
    return f"📂 {sec.number}. {sec.title}" if sec.number is not None else f"📂 {sec.title}"


def _render(parts: list[tuple[Section, list[str]]]) -> str:
    out: list[str] = []
    budget = MAX_LINES
    for sec, lines in parts:
        if budget <= 0:
            break
        out.append(_head(sec))
        for line in lines[:budget]:
            out.append(f"• {line}")
        budget -= min(len(lines), budget)
        out.append("")
    text = "\n".join(out).strip()
    return text if len(text) <= MAX_REPLY else text[: MAX_REPLY - 1].rstrip() + "…"


def outline(sections: list[Section]) -> str:
    rows = [f"{s.number}. {s.title}" if s.number is not None else s.title for s in sections]
    return "\n".join(rows)


def section_text(sections: list[Section], number: int) -> str | None:
    for sec in sections:
        if sec.number == number:
            return _render([(sec, list(sec.lines))])
    return None


def _expand(query_tokens: list[str]) -> list[str]:
    out: list[str] = []
    for q in query_tokens:
        out.append(q)
        for key, extra in SYNONYMS.items():
            if _same(q, key):
                out.extend(extra)
    return list(dict.fromkeys(out))


def _hits(query: list[str], tokens: list[str]) -> int:
    return sum(1 for q in query if any(_same(q, t) for t in tokens))


def answer(sections: list[Section], text: str) -> str:
    if not sections:
        return "Файл фактов не нашла (private/ФАКТЫ_ОБО_МНЕ.md). Без него отвечать нечем."
    raw_tokens = _tokens(text)
    if any(t in SECRET_WORDS or t.startswith(SECRET_PREFIXES) for t in raw_tokens):
        return SECRET_REPLY
    query = _expand(_words(text))
    hint = "Спроси словами («где я живу», «какая у меня почта») или /facts 3."
    if not query:
        return "Вот что у меня есть про тебя:\n" + outline(sections) + "\n\n" + hint
    scored: list[tuple[int, Section, list[str], bool]] = []
    for sec in sections:
        title_hits = _hits(query, _words(sec.title))
        matched = [line for line in sec.lines if _hits(query, _words(line))]
        score = 3 * title_hits + sum(_hits(query, _words(line)) for line in matched)
        if score:
            scored.append((score, sec, matched, title_hits > 0))
    if not scored:
        return "В файле про это ничего нет, выдумывать не буду.\n\nРазделы:\n" + outline(sections) + "\n\n" + hint
    scored.sort(key=lambda row: -row[0])
    top_score, top, top_lines, whole = scored[0]
    parts: list[tuple[Section, list[str]]] = [(top, list(top.lines) if whole else top_lines)]
    for score, sec, lines, _ in scored[1:3]:
        if lines and score * 3 >= top_score:  # a weak echo of one common word is noise, not an answer
            parts.append((sec, lines[:3]))
    return _render(parts)
