from __future__ import annotations

import hashlib
import re
from datetime import date, datetime

# Классика старших арканов (Райдер–Уэйт), не сленг. Модель говорит сама.
MAJOR = [
    ("Шут", "чистый старт, наивность, шаг в неизвестность без карты", "безрассудство, застрял, дурачится вместо дела"),
    ("Маг", "есть инструменты и воля, пора действовать", "распыляется, манипуляции, слова без дела"),
    ("Жрица", "интуиция, пауза, не всё стоит вытаскивать на свет", "игнор чутья, секреты вредят, туман"),
    ("Императрица", "тепло, тело, забота, рост, хочется уюта", "пустота, зависимость от чужой заботы, застой"),
    ("Император", "опора, структура, взрослые рамки", "контроль, холод, давит авторитет"),
    ("Иерофант", "традиции, учитель, «как принято»", "догма, чужой сценарий, бунт без смысла"),
    ("Влюблённые", "выбор сердцем, союз, честность к себе", "разлад, треугольник, выбирает не то"),
    ("Колесница", "движение, победа если руль в руках", "раздёрганность, конфликт направлений"),
    ("Сила", "мягкая власть над собой, не ломать", "страх, агрессия, срыв"),
    ("Отшельник", "нужно побыть одной/одному, свои ответы внутри", "изоляция, упёртость, никто не слышит"),
    ("Колесо Фортуны", "фаза сменяется, удачный поворот цикла", "полоса вниз, не цепляйся за старое"),
    ("Справедливость", "честный счёт, последствия, правда", "несправедливость, самообман, перекос"),
    ("Повешенный", "стоп и другой угол, сдача контроля", "жертвенность впустую, зависание"),
    ("Смерть", "конец главы, трансформация, надо отпустить", "цепляется за мёртвое, боится сменить кожу"),
    ("Умеренность", "баланс, смешать два мира без драмы", "перекос, нетерпение, крайности"),
    ("Дьявол", "привязка, похоть, привычка, сладкая клетка", "выход из петли, но ломка будет"),
    ("Башня", "обвал схемы, правда ударила", "тянет кризис, отрицает что уже сыпется"),
    ("Звезда", "восстановление, тихая вера, исцеление", "безверие, усталость ждать"),
    ("Луна", "неясность, страхи, сны, не всё правда", "обман раскрывается, но ещё зыбко"),
    ("Солнце", "ясность, радость, видно кто свой", "выгорание, показуха вместо тепла"),
    ("Суд", "вызов, пора ответить и выйти на новый уровень", "самосуд, тянет прошлое, не слышит зов"),
    ("Мир", "завершение круга, цельность, можно выдохнуть", "незакрытый гештальт, почти но не дошло"),
]

POSITIONS = ("фон / что было", "что сейчас", "совет")

DATE_RE = re.compile(r"\b(\d{1,2})[./](\d{1,2})(?:[./](\d{2,4}))?\b")
MONTHS = {
    "январ": 1, "феврал": 2, "март": 3, "апрел": 4, "ма": 5,
    "июн": 6, "июл": 7, "август": 8, "сентябр": 9, "октябр": 10,
    "ноябр": 11, "декабр": 12,
}
MONTH_RE = re.compile(
    r"\b(\d{1,2})\s+"
    r"(январ\w*|феврал\w*|марта|марте|март|апрел\w*|ма[йяе]|июн\w*|июл\w*|август\w*|сентябр\w*|октябр\w*|ноябр\w*|декабр\w*)"
    r"(?:\s+(\d{2,4}))?",
    re.IGNORECASE,
)
ZODIAC = [
    (1, 20, "Козерог"), (2, 19, "Водолей"), (3, 20, "Рыбы"), (4, 20, "Овен"),
    (5, 21, "Телец"), (6, 21, "Близнецы"), (7, 22, "Рак"), (8, 23, "Лев"),
    (9, 23, "Дева"), (10, 23, "Весы"), (11, 22, "Скорпион"), (12, 22, "Стрелец"),
    (12, 32, "Козерог"),
]


def _month_from_word(word: str) -> int | None:
    w = (word or "").lower()
    for key, num in MONTHS.items():
        if w.startswith(key):
            if key == "ма" and not (w.startswith("май") or w.startswith("мая") or w.startswith("мае")):
                if w.startswith("март"):
                    return 3
                continue
            return num
    return None


def parse_date(text: str) -> str | None:
    blob = text or ""
    m = DATE_RE.search(blob)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), m.group(3)
        year = date.today().year if not y else int(y)
        if year < 100:
            year += 2000
        try:
            return date(year, mo, d).isoformat()
        except ValueError:
            try:
                return date(year, d, mo).isoformat()
            except ValueError:
                pass
    m = MONTH_RE.search(blob)
    if m:
        d = int(m.group(1))
        mo = _month_from_word(m.group(2))
        y = m.group(3)
        year = date.today().year if not y else int(y)
        if year < 100:
            year += 2000
        if mo:
            try:
                return date(year, mo, d).isoformat()
            except ValueError:
                return None
    return None


def sun_sign(iso: str) -> str | None:
    try:
        dt = date.fromisoformat(iso)
    except ValueError:
        return None
    md = (dt.month, dt.day)
    if md >= (12, 22) or md <= (1, 19):
        return "Козерог"
    bounds = [
        ((1, 20), (2, 18), "Водолей"),
        ((2, 19), (3, 20), "Рыбы"),
        ((3, 21), (4, 19), "Овен"),
        ((4, 20), (5, 20), "Телец"),
        ((5, 21), (6, 20), "Близнецы"),
        ((6, 21), (7, 22), "Рак"),
        ((7, 23), (8, 22), "Лев"),
        ((8, 23), (9, 22), "Дева"),
        ((9, 23), (10, 22), "Весы"),
        ((10, 23), (11, 21), "Скорпион"),
        ((11, 22), (12, 21), "Стрелец"),
    ]
    for a, b, name in bounds:
        if a <= md <= b:
            return name
    return None


def _pick(seed: str, salt: str, avoid: set[int]) -> int:
    h = hashlib.sha256(f"{seed}|{salt}".encode("utf-8")).digest()
    n = int.from_bytes(h[:4], "big")
    for i in range(22):
        idx = (n + i) % 22
        if idx not in avoid:
            return idx
    return n % 22


def spread(seed: str, n: int = 3) -> list[tuple[str, str, str, str]]:
    used: set[int] = set()
    out: list[tuple[str, str, str, str]] = []
    for i, pos in enumerate(POSITIONS[:n]):
        idx = _pick(seed, f"card-{i}", used)
        used.add(idx)
        rev = hashlib.sha256(f"{seed}|rev-{i}".encode("utf-8")).digest()[0] % 2 == 1
        name, up, down = MAJOR[idx]
        orient = "перевёрнутая" if rev else "прямая"
        meaning = down if rev else up
        out.append((pos, name, orient, meaning))
    return out


def fortune_block(text: str, contact_name: str = "", today: date | None = None) -> str:
    today = today or date.today()
    born = parse_date(text) or ""
    seed = f"{today.isoformat()}|{born}|{(contact_name or '').lower()}|{text[:80]}"
    cards = spread(seed)
    sign = sun_sign(born) if born else None
    lines = [
        "Расклад таро (развлечение, не приговор и не 100% судьба):",
        f"день {today.isoformat()}" + (f", дата {born}" if born else "") + (f", знак {sign}" if sign else ""),
        "Карты:",
    ]
    for pos, name, orient, meaning in cards:
        lines.append(f"— {pos}: {name} ({orient}) — {meaning}")
    lines.append(
        "Как ответить: 3–5 коротких фраз, как владелец в личке этой девушке/человеку. "
        "Опирайся на КОНКРЕТНЫЕ карты и ориентацию, не копируй формулировки выше дословно. "
        "Назови 1–2 карты своими словами. Разные даты = разный сюжет, не один шаблон. "
        "Без салона и без «вселенная шепчет», без списков. "
        "Не копируй один и тот же прикол. "
        "Не обещай деньги/смерть/свадьбу как факт. Не приплетай фото и мемы из других сообщений."
    )
    return "\n".join(lines)


def is_fortune_intent(text: str) -> bool:
    blob = (text or "").lower()
    return bool(
        re.search(
            r"(погадай|погадать|гадан|таро|расклад|гороскоп|что по карт|по звезд|по звёзд|на сегодня карт)",
            blob,
        )
        or (parse_date(blob) and re.search(r"(что|как|ждёт|ждет|характер|знак|расклад)", blob))
    )
