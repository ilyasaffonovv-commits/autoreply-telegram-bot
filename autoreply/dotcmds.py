"""Dot-commands the owner types in any of their own Business chats (".coin", ".dice 20", ".bio …").

The bot sees the owner's outgoing message, sends the result into the chat in the owner's name and removes the
command message. Everything here is pure: it returns what to send and where; the engine does the sending."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass
from typing import Callable

DOT_RE = re.compile(r"^\.([a-zA-Zа-яА-ЯёЁ]{2,12})(?:\s+(.+))?$", re.S)
MAX_ARG = 400
ANIMATION_FRAMES = 12  # one message edited up to 12 times
TYPING_DEFAULT = 20
TYPING_MAX = 60

BALL = (
    "Бесспорно", "Предрешено", "Никаких сомнений", "Определённо да", "Можешь быть уверен",
    "Мне кажется, да", "Вероятнее всего", "Хорошие перспективы", "Знаки говорят «да»", "Да",
    "Пока не ясно, попробуй снова", "Спроси позже", "Лучше не рассказывать", "Сейчас нельзя предсказать",
    "Сконцентрируйся и спроси опять", "Даже не думай", "Мой ответ «нет»", "По моим данным «нет»",
    "Перспективы не очень хорошие", "Весьма сомнительно",
)
RPS = {"к": "✊ камень", "н": "✌️ ножницы", "б": "✋ бумага"}
RPS_BEATS = {"к": "н", "н": "б", "б": "к"}
RPS_ALIASES = {"камень": "к", "ножницы": "н", "бумага": "б", "rock": "к", "scissors": "н", "paper": "б"}

HEART_SHAPE = (  # X = a heart emoji, . = background
    ".XX...XX.",
    "XXXX.XXXX",
    "XXXXXXXXX",
    "XXXXXXXXX",
    ".XXXXXXX.",
    "..XXXXX..",
    "...XXX...",
    "....X....",
)
FIGURE_HEARTS = ("❤️", "🧡", "💛", "💚", "🩵", "💙", "💜", "🩷", "🤎", "🤍", "💗")  # 11 colours: 11 wave frames + 1 solid
FIGURE_BG = "⬛"
FIRE_HEIGHT = 5  # a pyramid of fire in a 9x5 field
FIRE_WIDTH = 2 * FIRE_HEIGHT - 1
MOON = ("🌑", "🌒", "🌓", "🌔", "🌕", "🌖", "🌗", "🌘")
CLOCK = ("🕐", "🕑", "🕒", "🕓", "🕔", "🕕", "🕖", "🕗", "🕘", "🕙", "🕚", "🕛")

# canonical name for every alias (English and Russian words the owner may type)
ALIASES = {
    "тролл": "roast", "прожарка": "roast", "спам": "spam", "повтор": "spam",
    "монетка": "coin", "кубик": "dice", "шар": "ball", "любовь": "love", "выбери": "choose", "пинг": "ping",
    "помощь": "help", "био": "bio", "имя": "name", "гпт": "gpt",
    "сердца": "hearts", "сердечки": "hearts", "луна": "moon", "часы": "clock",
    "печатает": "typing", "онлайн": "online", "запись": "rec",
    "гуль": "ghoul", "бомба": "bomb", "загрузка": "load", "хакер": "hack", "огонь": "fire", "печать": "type",
    "слот": "slot", "слоты": "slot", "дартс": "dart", "баскет": "basket", "футбол": "football", "боулинг": "bowling",
    "комплимент": "compliment", "подкат": "pickup", "факт": "fact", "гороскоп": "horoscope", "стоп": "stop",
    "ротация": "rotate", "статус": "rotate", "автобио": "rotate", "казино": "slot", "казик": "slot",
}
DICE_EMOJI = {"slot": "🎰", "dart": "🎯", "basket": "🏀", "football": "⚽", "bowling": "🎳"}
GHOUL_START = 1000
# Telegram lets a bot edit one chat about once a second, so the count speeds up by jumping further each frame:
# 1, 1, 2, 3, 5, 8, 13, 21, 34, 54 subtractions per frame = 142 in total, 1000 → 6, in about 11 seconds.
GHOUL_JUMPS = (1, 1, 2, 3, 5, 8, 13, 21, 34, 54)
GHOUL_CAPTIONS = (
    "😶 Спокойно. Я просто считаю…",
    "🙂 Всё нормально…",
    "😐 Главное — не думать о голоде",
    "😬 Считаю быстрее…",
    "😰 Голод растёт…",
    "😖 Я не могу остановиться…",
    "🩸 Голод… голод… голод…",
    "😵 Я теряю контроль…",
    "👁 Глаза краснеют…",
    "😱 Ещё чуть-чуть…",
)
GHOUL_DELAYS = (1.3, 1.1, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.6)  # x DOT_STEP_SEC; the last one is the drum roll
FACTS = (
    "У осьминога три сердца, а кровь голубая.",
    "Венера вращается в обратную сторону, и сутки там длиннее года.",
    "Вомбаты какают кубиками.",
    "Сердце у креветки находится в голове.",
    "Слоны не умеют прыгать.",
    "Мёд не портится: в гробницах Египта находили мёд, которому тысячи лет.",
    "Ботанически банан — ягода, а клубника — нет.",
    "Молния нагревает воздух примерно до 30 000 градусов, это жарче поверхности Солнца.",
    "У кошек во сне проходит около двух третей жизни.",
)
COMPLIMENTS = (
    "{n}, с тобой даже понедельник становится нормальным днём.",
    "{n}, у тебя классное чувство юмора, редкая вещь.",
    "{n}, ты из тех людей, рядом с которыми легко быть собой.",
    "{n}, у тебя очень тёплая энергетика.",
    "{n}, ты красиво думаешь. Это видно сразу.",
    "{n}, спасибо, что ты есть, правда.",
    "{n}, твоя улыбка заряжает лучше любого кофе.",
    "{n}, ты делаешь этот чат лучше.",
)
PICKUPS = (
    "Ты случайно не Wi-Fi? Потому что я чувствую связь.",
    "Тебе не жарко? Ты же огонь.",
    "Я бы предложил кофе, но ты и так бодришь одним сообщением.",
    "Скажи, у тебя в роду были звёзды? Потому что ты светишься.",
    "У меня плохая память, но тебя я бы запомнил с первого раза.",
    "Ты как мой любимый трек: поставил на повтор и не надоело.",
    "У тебя есть карта? А то я потерялся в твоих глазах.",
)
# The fake dossier at the end of ".хакер": only the name is real (from the chat); everything else is absurd on purpose,
# so it makes people laugh instead of scaring them, and no plausible address can ever match a real one.
DOSSIER_ADDRESSES = (
    "ул. Придуманная, д. 404 (г. Нигде)",
    "проспект Несуществующих Улиц, д. 0",
    "Тридевятое царство, ул. Сказочная, д. 3",
    "г. Где-то-там, ул. Какая-то, кв. 13",
    "переулок Ага-Конечно, д. 1/2",
)
DOSSIER_PASSWORDS = ("12345", "qwerty", "password", "пароль123", "111111")
DOSSIER_SEARCHES = (
    "«как выглядеть умным»",
    "«почему холодильник пустой, если я его только что открывал»",
    "«сколько стоит почка, шутка»",
    "«что такое вторник»",
    "«как не есть в 3 ночи»",
)
DOSSIER_VERDICTS = (
    "подозрительно хороший человек",
    "опасен только для холодильника",
    "слишком красивый для тюрьмы",
    "заслуживает пельмени",
    "виновен в том, что он классный",
)
ROTATE_MIN_ITEMS = 2
ROTATE_MAX_ITEMS = 6
BIO_MAX = 140
HOROSCOPE = (
    "Сегодня звёзды советуют не откладывать важное. Кроме сна.",
    "Тебя ждёт приятная неожиданность, скорее всего в телефоне.",
    "Сегодня хороший день сказать «да» тому, что давно хотелось.",
    "Венера в хорошем настроении: самое время написать тому, о ком думаешь.",
    "Осторожнее с импульсивными покупками, но не со смелыми идеями.",
    "День будет лёгким, если ты не будешь брать лишнего на себя.",
)


# ".тролл": friendly teasing between friends (no slurs, no threats, nothing about looks, family or origin)
TROLLS = (
    "{n}, ты как Wi-Fi в лифте: вроде есть, а толку ноль.",
    "{n}, у тебя уверенность уровня «я быстро починю», а потом три часа и перезагрузка.",
    "{n}, ты такой пунктуальный, что опоздал даже на собственное опоздание.",
    "{n}, мозг у тебя как браузер: открыто сорок вкладок и где-то играет музыка, непонятно где.",
    "{n}, твой режим дня: «ещё пять минут» и внезапно вечер.",
    "{n}, ты как обновление Windows: появляешься, когда меньше всего ждут.",
    "{n}, ты не тормоз, ты просто в режиме экономии энергии.",
    "{n}, у тебя талант: любое «на минутку» превращать в экспедицию.",
    "{n}, ты как телефон на одном проценте: все нервничают, а ты спокоен.",
    "{n}, ты думал полчаса и выбрал первое, что пришло в голову. Достойно.",
    "{n}, твой план всегда идеальный, пока не встретится с реальностью.",
    "{n}, ты как кот: делаешь вид, что всё контролируешь, а потом падаешь с дивана.",
)
SPAM_MAX = 8  # one ".спам" never sends more than this many messages
SPAM_DEFAULT = 3
SPAM_TEXT_MAX = 300


@dataclass
class DotResult:
    chat_text: str | None = None  # goes into the chat, in the owner's name
    owner_note: str | None = None  # shown to the owner only (bot DM), never to the contact
    profile: tuple[str, str] | None = None  # ("bio" | "name", value): needs the engine's Business API call
    llm_prompt: str | None = None  # ".gpt": the engine asks the model in the background
    animation: list[str] | None = None  # one message, edited frame by frame
    step_factor: float = 1.0  # multiplies the pause between animation frames
    delays: tuple[float, ...] | None = None  # ...or one multiplier per gap between two frames
    typing: tuple[str, int] | None = None  # (chat action, seconds) shown in the chat
    repeat: tuple[str, int] | None = None  # (text, times): that many separate messages, a pause between them
    dice: str | None = None  # Telegram's own animated dice (🎰 🎯 🏀 ⚽ 🎳)
    stop: bool = False  # ".стоп": cancel the running animation in this chat
    rotate: list[str] | None = None  # ".ротация а | б | в": bio texts to cycle through
    rotate_stop: bool = False  # ".ротация стоп"


def render_bio(item: str, now: str) -> str:
    """"{time}" in a rotating bio text becomes the current HH:MM."""
    return item.replace("{time}", now)


def canonical(name: str) -> str:
    n = (name or "").lower()
    return ALIASES.get(n, n)


def parse_dot(text: str) -> tuple[str, str] | None:
    m = DOT_RE.match((text or "").strip())
    if not m:
        return None
    return m.group(1).lower(), (m.group(2) or "").strip()[:MAX_ARG]


def _ping(_a: str, _r: random.Random) -> DotResult:
    return DotResult(chat_text="🏓 понг")


def coin_frames(result: str) -> list[str]:
    return ["🪙 Подбрасываю…", "🌀 Монета крутится…", "🪙 Падает…", f"🪙 {result}"]


def _coin(_a: str, r: random.Random) -> DotResult:
    return DotResult(animation=coin_frames(r.choice(("Орёл", "Решка"))))


def _dice(a: str, r: random.Random) -> DotResult:
    if not a:
        return DotResult(dice="🎲")  # Telegram's own rolling dice
    try:
        sides = int(a.split()[0])
    except ValueError:
        return DotResult(owner_note="Формат: .dice [число сторон], например .dice 20")
    if not 2 <= sides <= 1_000_000:
        return DotResult(owner_note="Сторон должно быть от 2 до 1000000.")
    return DotResult(chat_text=f"🎲 {r.randint(1, sides)} (из {sides})")


def _rps(a: str, r: random.Random) -> DotResult:
    mine = r.choice(tuple(RPS))
    word = a.strip().lower()
    yours = RPS_ALIASES.get(word, word[:1])
    if yours not in RPS:
        return DotResult(owner_note="Формат: .rps к|н|б (камень, ножницы, бумага)")
    if yours == mine:
        verdict = "ничья"
    elif RPS_BEATS[yours] == mine:
        verdict = "я победил"
    else:
        verdict = "я проиграл"
    return DotResult(chat_text=f"{RPS[yours]} против {RPS[mine]}: {verdict}")


def _ball(a: str, r: random.Random) -> DotResult:
    if not a:
        return DotResult(owner_note="Формат: .ball вопрос")
    return DotResult(animation=["🎱 Трясу шар…", "🔮 Туман рассеивается…", f"🔮 {a}\n{r.choice(BALL)}"])


def _love(a: str, r: random.Random) -> DotResult:
    who = a or "тобой"
    return DotResult(chat_text=f"❤️ Совместимость с {who}: {r.randint(0, 100)}%")


def _choose(a: str, r: random.Random) -> DotResult:
    options = [p.strip() for p in re.split(r"\s*(?:\||,|\bили\b)\s*", a) if p.strip()]
    if len(options) < 2:
        return DotResult(owner_note="Формат: .choose пицца | суши | шаурма")
    return DotResult(chat_text=f"🤔 Выбираю: {r.choice(options)}")


def _gpt(a: str, _r: random.Random) -> DotResult:
    if not a:
        return DotResult(owner_note="Формат: .gpt вопрос")
    return DotResult(llm_prompt=a)


def hearts_frames() -> list[str]:
    """A heart drawn out of hearts. A rainbow wave runs down it (11 frames), the last frame is a plain red one."""
    n = len(FIGURE_HEARTS)
    frames = []
    for f in range(n):
        rows = [
            "".join(FIGURE_HEARTS[(f + r) % n] if cell == "X" else FIGURE_BG for cell in line)
            for r, line in enumerate(HEART_SHAPE)
        ]
        frames.append("\n".join(rows))
    frames.append("\n".join("".join("❤️" if cell == "X" else FIGURE_BG for cell in line) for line in HEART_SHAPE))
    return frames


def _hearts(_a: str, _r: random.Random) -> DotResult:
    return DotResult(animation=hearts_frames())


def _moon(_a: str, _r: random.Random) -> DotResult:
    return DotResult(animation=["".join(MOON[(i + j) % len(MOON)] for j in range(5)) for i in range(ANIMATION_FRAMES)])


def _clock(_a: str, _r: random.Random) -> DotResult:
    return DotResult(animation=[CLOCK[i % len(CLOCK)] for i in range(ANIMATION_FRAMES)])


def ghoul_frames() -> list[str]:
    """1000 − 7 = 993, 993 − 7 = 986 … but each frame jumps further than the last, with a caption and a hunger bar."""
    total = sum(GHOUL_JUMPS)
    frames, done = [], 0
    for jump, caption in zip(GHOUL_JUMPS, GHOUL_CAPTIONS):
        done += jump
        now = GHOUL_START - 7 * done
        frames.append(f"{caption}\n{now + 7} − 7 = {now}\n🩸 Голод: {bar(done * 100 // total)} {done * 100 // total}%")
    frames.append(f"👹 Я — ГУЛЬ\n💀 0\n🩸 Голод: {bar(100)} 100%")  # 1000 = 7 * 142 + 6, so the row ends on 6
    return frames


def _ghoul(_a: str, _r: random.Random) -> DotResult:
    return DotResult(animation=ghoul_frames(), delays=GHOUL_DELAYS)


def bomb_frames() -> list[str]:
    return [f"💣 {n}" if n % 2 == 0 else f"🧨 {n}" for n in range(10, 0, -1)] + ["💥 БУМ!"]


def _bomb(_a: str, _r: random.Random) -> DotResult:
    return DotResult(animation=bomb_frames())


def bar(percent: int, width: int = 10) -> str:
    filled = percent * width // 100
    return "▓" * filled + "░" * (width - filled)


def load_frames(title: str = "Загрузка") -> list[str]:
    steps = [0, 9, 18, 27, 36, 45, 55, 64, 73, 82, 91, 100]
    frames = [f"⏳ {title}\n{bar(p)} {p}%" for p in steps[:-1]]
    return frames + [f"✅ {title}\n{bar(100)} 100%"]


def _load(a: str, _r: random.Random) -> DotResult:
    return DotResult(animation=load_frames(a or "Загрузка"))


def hack_frames(target: str = "Пентагон", rng: random.Random | None = None) -> list[str]:
    """A fake terminal: the log grows line by line under a progress bar. All made up, and the last line says so."""
    r = rng or random.Random()
    ip = f"203.0.113.{r.randint(2, 250)}"  # a documentation address range: never a real host
    code = lambda: "".join(r.choice("0123456789abcdef") for _ in range(12))  # noqa: E731
    log = (
        f"🌐 Подключаюсь к {ip}…",
        "🔍 Сканирую порты: 22 · 80 · 443 · 8080",
        "🛡 Найден файрвол… обхожу",
        f"🔑 Подбираю пароль: {code()}…",
        f"🔑 Подбираю пароль: {code()}…",
        "🔓 Пароль найден: ********",
        "📂 Скачиваю секретные файлы: 37%",
        "📂 Скачиваю секретные файлы: 100%",
        "🧹 Заметаю следы…",
    )
    frames = []
    for i in range(len(log)):
        pct = (i + 1) * 100 // (len(log) + 1)
        frames.append(f"💻 ВЗЛОМ · {target}\n{bar(pct)} {pct}%\n\n" + "\n".join(log[: i + 1]))
    dossier = (
        f"📛 Имя: {target}",
        f"🌐 IP: {ip}",
        f"📍 Адрес: {r.choice(DOSSIER_ADDRESSES)}",
        f"🔑 Пароль: {r.choice(DOSSIER_PASSWORDS)}",
        f"📱 Заряд телефона: {r.choice(('3%', '1%', '0,5%'))}",
        f"🔎 Последний запрос: {r.choice(DOSSIER_SEARCHES)}",
        f"🕵️ Вердикт: {r.choice(DOSSIER_VERDICTS)}",
    )
    frames.append(f"✅ ВЗЛОМ ЗАВЕРШЁН · {target}\n{bar(100)} 100%\n\n" + "\n".join(dossier) + "\n\n🤡 Всё выдумано, расслабься 😄")
    return frames


def _hack(a: str, r: random.Random) -> DotResult:
    return DotResult(animation=hack_frames(a or "Пентагон", r))


def fire_frames() -> list[str]:
    """A pyramid of fire grows in a dark field, flickers with comets and sparks, then blows up and settles."""

    def grid(height: int, over: dict[tuple[int, int], str] | None = None, all_cells: str | None = None) -> str:
        rows, mid = [], FIRE_WIDTH // 2
        for r in range(FIRE_HEIGHT):
            width = 2 * (r - (FIRE_HEIGHT - height)) + 1  # the pyramid is anchored to the bottom row
            row = []
            for c in range(FIRE_WIDTH):
                if width > 0 and abs(c - mid) <= width // 2:
                    row.append((over or {}).get((r, c)) or all_cells or "🔥")
                else:
                    row.append(FIGURE_BG)
            rows.append("".join(row))
        return "\n".join(rows)

    mid = FIRE_WIDTH // 2
    full = FIRE_HEIGHT
    frames = [grid(h) for h in range(1, full + 1)]  # 5 frames: the fire grows
    frames += [
        grid(full, {(0, mid): "☄️"}),
        grid(full, {(0, mid): "✨", (1, mid): "☄️"}),
        grid(full, {(0, mid): "💥", **{(1, c): "☄️" for c in range(mid - 1, mid + 2)}}),
        grid(full, {(0, mid): "💥", **{(1, c): "☄️" for c in range(mid - 1, mid + 2)}, (2, mid): "💥"}),
        grid(full, {(r, c): "💥" for r in range(3) for c in range(FIRE_WIDTH)}),
        grid(full, all_cells="💥"),
    ]
    frames.append(grid(full) + "\n🔥 ЖАРКО 🔥")
    return frames


def _fire(_a: str, _r: random.Random) -> DotResult:
    return DotResult(animation=fire_frames())


def typewriter_frames(text: str, max_frames: int = ANIMATION_FRAMES) -> list[str]:
    """The text grows from the left, like it is being typed (a cursor ▌ until the last frame)."""
    n = len(text)
    steps = min(max_frames, n)
    if steps <= 1:
        return [text]
    cuts = sorted({-(-n * (i + 1) // steps) for i in range(steps)})
    return [text[:c] + ("▌" if c < n else "") for c in cuts]


def _type(a: str, _r: random.Random) -> DotResult:
    if not a:
        return DotResult(owner_note="Формат: .печать текст (он появится как будто набирается)")
    return DotResult(animation=typewriter_frames(a))


def _dice_cmd(name: str) -> Callable[[str, random.Random], DotResult]:
    return lambda _a, _r: DotResult(dice=DICE_EMOJI[name])


def _compliment(a: str, r: random.Random) -> DotResult:
    return DotResult(chat_text="💛 " + r.choice(COMPLIMENTS).format(n=a or "Слушай"))


def _pickup(_a: str, r: random.Random) -> DotResult:
    return DotResult(chat_text="😏 " + r.choice(PICKUPS))


def _fact(_a: str, r: random.Random) -> DotResult:
    return DotResult(chat_text="🧠 А ты знал? " + r.choice(FACTS))


def _horoscope(a: str, r: random.Random) -> DotResult:
    head = f"🔮 Гороскоп{(' для ' + a) if a else ''}: "
    return DotResult(chat_text=head + r.choice(HOROSCOPE))


def _roast(a: str, r: random.Random) -> DotResult:
    return DotResult(chat_text="😈 " + r.choice(TROLLS).format(n=a or "Слушай"))


def _spam(a: str, _r: random.Random) -> DotResult:
    m = re.match(r"^\s*(\d{1,3})\s+(.+)$", a or "", re.S)
    count, text = (int(m.group(1)), m.group(2)) if m else (SPAM_DEFAULT, a or "")
    text = text.strip()[:SPAM_TEXT_MAX]
    if not text:
        return DotResult(
            owner_note=f"Формат: .спам [N] текст (N от 1 до {SPAM_MAX}, без N будет {SPAM_DEFAULT}). .стоп останавливает."
        )
    return DotResult(repeat=(text, max(1, min(count, SPAM_MAX))))


def _stop(_a: str, _r: random.Random) -> DotResult:
    return DotResult(stop=True)


def _rotate(a: str, _r: random.Random) -> DotResult:
    usage = (
        f".ротация текст1 | текст2 | … — био меняется по кругу ({ROTATE_MIN_ITEMS}–{ROTATE_MAX_ITEMS} текстов, "
        "{time} = текущее время); .ротация стоп — остановить"
    )
    if a.lower() in {"стоп", "stop", "off", "выкл"}:
        return DotResult(rotate_stop=True)
    items = [p.strip() for p in a.split("|") if p.strip()]
    if not (ROTATE_MIN_ITEMS <= len(items) <= ROTATE_MAX_ITEMS):
        return DotResult(owner_note="Формат: " + usage)
    if any(len(render_bio(i, "00:00")) > BIO_MAX for i in items):
        return DotResult(owner_note=f"Каждый текст до {BIO_MAX} символов.")
    return DotResult(rotate=items)


def _typing_secs(a: str) -> int | None:
    if not a:
        return TYPING_DEFAULT
    try:
        return max(1, min(TYPING_MAX, int(a.split()[0])))
    except ValueError:
        return None


def _typing(a: str, _r: random.Random) -> DotResult:
    secs = _typing_secs(a)
    if secs is None:
        return DotResult(owner_note=f"Формат: .печатает [секунд, до {TYPING_MAX}]")
    return DotResult(typing=("typing", secs))


def _rec(a: str, _r: random.Random) -> DotResult:
    secs = _typing_secs(a)
    if secs is None:
        return DotResult(owner_note=f"Формат: .запись [секунд, до {TYPING_MAX}]")
    return DotResult(typing=("record_voice", secs))


def _online(a: str, r: random.Random) -> DotResult:
    out = _typing(a, r)
    out.owner_note = (
        "Настоящий статус «в сети» бот поставить не может (Telegram не даёт). "
        "Показываю собеседнику «печатает…» на это время."
    )
    return out


def _bio(a: str, _r: random.Random) -> DotResult:
    if not a:
        return DotResult(owner_note="Формат: .bio новый текст (до 140 символов) или .bio clear")
    value = "" if a.lower() in {"clear", "-", "очистить"} else a
    if len(value) > 140:
        return DotResult(owner_note=f"Био до 140 символов, у тебя {len(value)}.")
    return DotResult(profile=("bio", value))


def _name(a: str, _r: random.Random) -> DotResult:
    if not a:
        return DotResult(owner_note="Формат: .name Имя [Фамилия]")
    if len(a.split(None, 1)[0]) > 64 or len(a) > 129:
        return DotResult(owner_note="Имя до 64 символов, фамилия тоже.")
    return DotResult(profile=("name", a))


HELP_LINES = (
    ".coin — монетка (подбрасывается в одном сообщении)",
    ".dice — настоящий анимированный кубик Telegram; .dice N — число от 1 до N",
    ".rps к|н|б — камень-ножницы-бумага",
    ".ball вопрос — шар судьбы",
    ".love [имя] — совместимость",
    ".choose а | б | в — выбрать за тебя",
    ".gpt вопрос — короткий ответ модели",
    f".сердца — сердце из сердечек, цвета бегут по нему волной, {ANIMATION_FRAMES} кадров в одном сообщении",
    ".огонь — костёр растёт, искрит и взрывается; .луна / .часы / .бомба — другие анимации",
    ".гуль — 1000 − 7 с подписями и всё быстрее, до нуля за ~11 секунд; .стоп останавливает",
    ".хакер [кого] — шуточный «взлом» и абсурдное досье (без аргумента — с именем собеседника); .загрузка [текст] — полоска загрузки",
    ".печать текст — текст появляется как будто набирается",
    ".слот (.казино) / .дартс / .баскет / .футбол / .боулинг — настоящие анимированные кубики Telegram",
    ".комплимент [имя] / .подкат / .факт / .гороскоп [знак] — готовые фразы; .тролл [имя] — дружеская подколка",
    f".спам [N] текст — текст N раз отдельными сообщениями (до {SPAM_MAX}, по умолчанию {SPAM_DEFAULT}); .стоп останавливает",
    f".печатает [сек] — «печатает…» в чате (до {TYPING_MAX} сек); .запись — «записывает голосовое»",
    ".ping — понг",
    ".bio текст|clear — био профиля",
    ".ротация а | б | в (.статус, .автобио) — био в профиле само меняется по кругу раз в 15 минут ({time} = время); .ротация стоп",
    ".name Имя [Фамилия] — имя профиля",
)


def _help(_a: str, _r: random.Random) -> DotResult:
    return DotResult(owner_note="Команды с точкой (набираешь в любом личном чате, я убираю команду и отвечаю):\n" + "\n".join(HELP_LINES))


COMMANDS: dict[str, Callable[[str, random.Random], DotResult]] = {
    "help": _help,
    "ping": _ping,
    "coin": _coin,
    "dice": _dice,
    "rps": _rps,
    "ball": _ball,
    "love": _love,
    "choose": _choose,
    "gpt": _gpt,
    "hearts": _hearts,
    "moon": _moon,
    "clock": _clock,
    "ghoul": _ghoul,
    "bomb": _bomb,
    "load": _load,
    "hack": _hack,
    "fire": _fire,
    "type": _type,
    "slot": _dice_cmd("slot"),
    "dart": _dice_cmd("dart"),
    "basket": _dice_cmd("basket"),
    "football": _dice_cmd("football"),
    "bowling": _dice_cmd("bowling"),
    "compliment": _compliment,
    "pickup": _pickup,
    "fact": _fact,
    "horoscope": _horoscope,
    "stop": _stop,
    "roast": _roast,
    "spam": _spam,
    "rotate": _rotate,
    "typing": _typing,
    "rec": _rec,
    "online": _online,
    "bio": _bio,
    "name": _name,
}
LONG_RUNNING = frozenset(
    {"coin", "ball", "hearts", "moon", "clock", "ghoul", "bomb", "load", "hack", "fire", "type", "typing", "rec", "online", "spam"}
)


def is_known(name: str) -> bool:
    return canonical(name) in COMMANDS


def run_dot(name: str, args: str, rng: random.Random | None = None) -> DotResult | None:
    fn = COMMANDS.get(canonical(name))
    if fn is None:
        return None
    return fn(args, rng or random.Random())
