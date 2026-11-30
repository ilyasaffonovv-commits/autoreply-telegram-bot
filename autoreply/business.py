from __future__ import annotations

import random
import re
import time
import zlib
from datetime import datetime
from typing import Any, Callable


MALE_A_NAMES = {
    "никита",
    "саша",
    "саня",
    "женя",
    "дима",
    "миша",
    "паша",
    "костя",
    "вова",
    "ваня",
    "боря",
    "толя",
    "витя",
    "лёша",
    "леша",
    "гоша",
    "жора",
    "данила",
    "никитос",
}
FEMALE_NAMES = {
    "алина",
    "катя",
    "екатерина",
    "настя",
    "анастасия",
    "даша",
    "дария",
    "дарья",
    "юля",
    "юлия",
    "вика",
    "виктория",
    "полина",
    "соня",
    "софия",
    "маша",
    "мария",
    "ксюша",
    "ксения",
    "лиза",
    "елизавета",
    "ира",
    "ирина",
    "оля",
    "ольга",
    "таня",
    "татьяна",
    "вера",
    "лена",
    "елена",
    "света",
    "светлана",
    "инна",
    "рита",
    "маргарита",
    "кира",
    "мила",
    "милана",
    "варя",
    "варвара",
    "аня",
    "анна",
    "наташа",
    "наталья",
    "галя",
    "галина",
    "василиса",
    "алиса",
    "альбина",
    "диана",
    "кристина",
    "карина",
    "марина",
    "валерия",
    "лера",
    "ника",
    "ева",
    "миа",
    "жанна",
    "оксана",
    "яна",
    "ульяна",
    "снежана",
    "kate",
    "katya",
    "alina",
    "nastya",
    "dasha",
    "yulia",
    "julia",
    "vika",
    "polina",
    "sonya",
    "masha",
    "lisa",
    "ira",
    "olya",
    "tanya",
    "lena",
    "sveta",
    "nina",
    "anna",
    "anya",
    "maria",
    "marie",
    "alice",
    "alisa",
    "vera",
    "milana",
    "kristina",
    "daria",
    "sofia",
    "sophia",
    "eva",
    "mia",
    "nika",
    "lera",
    "marina",
    "valeria",
    "victoria",
    "ksenia",
    "elena",
    "olga",
    "natalia",
    "natalie",
    "jane",
    "jenny",
    "vasilisa",
}
FEMALE_USER_RE = re.compile(
    r"(miss|girl|lady|angel|babe|princess|queen|fem|жен|дев|алин|маш|катю|наст|даш|юл|viki|vika)",
    re.IGNORECASE,
)
MALE_USER_RE = re.compile(r"(^mr|\bbro\b|boy|king|муж|vader|dark_mastiff)", re.IGNORECASE)
MALE_ADDRESS_RE = re.compile(
    r"(?i)\b(бро|братан|братишка|братик|мужик|красавчик|кент)[,!.]?\b"
)
TROLL_RE = re.compile(
    r"("
    r"могаю|ебемся|ебёмся|забыть не можешь|"
    r"ты лох|пидор|дегенерат|урод ты|конченый|"
    r"ботяр|ботлан|"
    r"свистн\w*\s+в\s+хуй|ща те пизда|те пизда придет|"
    r"ебаный стыд|мама твоя|"
    r"пососи|иди нахуй|нахуй иди|"
    r"ты тупой|даун ты|хуйло|чмо\b|мразь"
    r")",
    re.IGNORECASE,
)
HOSTILE_RE = re.compile(
    r"(?i)("
    r"нихуя|пизда|нахуй|хуй\b|ебан|сука ты|ты чмо|"
    r"ботяр|ботлан"
    r")"
)
PERSONA_LOCK = (
    "КОНЕЦ ВАЖНЕЕ. Отвечай как в личке, по последнему сообщению: обычно 1-3 коротких сообщения подряд, каждое с новой строки "
    "(реакция, потом суть, потом может вопрос), как в примерах; на «привет», «ага», «ахах» хватит одного. "
    "Каждое сообщение до 40 символов, без точки в конце. "
    "Запрещено: бот, ИИ, я живой, длинное тире, давай поспим, давай о другом, выдуманные бабушки/дача/время. "
    "Не психолог: нельзя «как настроение», «спокойно расскажи», «давай позже», допрос каждым сообщением. "
    "Если человеку плохо: коротко жесть/пиздец, без анкеты. "
    "Не выдумывай работу, курьера, смену, заказы, «после работы», точное время и «жду тебя там». "
    "Примеры стиля — только манера. Не вставляй жару, зной, сон, дачу, если в ЭТОМ сообщении этого нет. "
    "Не юли: «том самом месте», «ты сам не знаешь куда», «просто пошумим». "
    "Не обещай «ща зайду», «пригласил», звонок в тг. Только если он прямо зовёт в катку: «ща гляну», в остальных случаях это не ответ. "
    "Факты обо мне ниже — можно опираться. Чего нет в фактах — не выдумывай. "
    "Наезд или тупой рофл: подколи по фразе, не мораль. Девушке без бро. Бате без мата. Не повторяй его слова. "
    "Подруге и знакомым шутки, мат и подколы принимай легко: подыграй, ответь шуткой или посмейся. "
    "Не одёргивай и не спорь («чего ты несёшь», «ты че», «не неси»), не изображай обиду без повода. "
    "Не лепи пустые заглушки «ну бывает», «жиза», «жесть конечно», «по факту», «типа того»: если сказать нечего по делу, коротко переспроси или отшутись."
)
INVITE_RE = re.compile(
    r"(?i)("
    r"\bго\b|"
    r"не хочешь|"
    r"хочешь в|"
    r"зайд[ие]|"
    r"в дот|"
    r"\bкатку\b|"
    r"\bдуо\b|"
    r"играть|"
    r"гуля(ть|ем)|"
    r"ful\s*stack|"
    r"давай (в|на|играть|катку|дот|гулят)|"
    r"будем\??|"
    r"рейтинг|"
    r"в\s*\d{1,2}\b|"
    r"когда смож"
    r")"
)
PLAN_RE = re.compile(
    r"(?i)(какие планы|что делаешь|чем занят|до скольк|во сколько|через сколько|"
    r"ты всё\??|кем работаешь|когда смож|сегодня будем)"
)
REMEMBER_RE = re.compile(r"(?i)(помнишь|ты не помнишь|напомни)")
GREET_RE = re.compile(
    r"(?i)^(ну\s+)?(привет|прив\b|здаров|здравств|ку\b|хай|хело|hello|hi\b|че как|чё как|как дела|как ты)\b"
)
ASK_RE = re.compile(
    r"(?i)^(а\s+)?(что|че|чё|как|где|когда|почему|зачем|кто|какой|какая|какие|куда|откуда|можно|сможешь|хочешь)\b"
)
CLOSE_RE = re.compile(r"(кис|малыш|любим|зая|родн|солныш|сиськ|голая|голое)", re.IGNORECASE)
NSFW_OFFER_RE = re.compile(r"(сиськ|хуй скин|скинешь хуй|голое|голая|интим|18\+|нюдс)", re.IGNORECASE)
DAD_RE = re.compile(r"(батя|папа|отец|сынок|сынуля)", re.IGNORECASE)
GIRL_CLAIM_RE = re.compile(r"(?i)\b(я\s+(девочка|девушка|женского|баба)|я девчонка)\b")
BOY_CLAIM_RE = re.compile(r"(?i)\b(я\s+(парень|мальчик|мужского|мужик))\b")
YES_RE = re.compile(r"(?i)^(да|ага|угу|yes|lf)\s*[)!.]*$")
NO_RE = re.compile(r"(?i)^(нет|не|no)\s*[)!.]*$")
ASK_GIRL_RE = re.compile(r"(?i)ты\s+(девочка|девушка|женского)")


DEFAULT_OWNER_FACTS = (
    "я владелец аккаунта. имя, возраст, город, работа и увлечения: впиши свои факты сюда или командой в боте. "
    "незнакомцам коротко и сухо. своим как они пишут. автобиографию и резюме в чат не лить. "
    "что делаешь / где ты: коротко и размыто («да так», «дома», «по делам»), конкретное занятие, место и время не называй. "
    "деньги, прайс, заказы не решать: «сам скажу». встречи не назначать: «хз пока». "
    "факты не вываливать списком. чего нет здесь не выдумывать."
)
REWRITE_GENDER = (
    "Перепиши ту же мысль коротко. Собеседница — ДЕВУШКА. "
    "Нельзя: бро, братан, мужик, красавчик, сам как к парню. "
    "Можно тепло или спокойно, без пацанского тона и без быдла."
)


def guess_contact_gender(first_name: str | None, username: str | None) -> str:
    name = (first_name or "").strip()
    user = (username or "").strip()
    blob = f"{name} {user}".strip()
    if not blob:
        return "unknown"
    low = name.lower()
    first_token = low.split()[0] if low else ""
    if first_token in FEMALE_NAMES or low in FEMALE_NAMES:
        return "female"
    if FEMALE_USER_RE.search(blob) and not MALE_USER_RE.search(blob):
        return "female"
    if MALE_USER_RE.search(blob):
        return "male"
    if low in MALE_A_NAMES:
        return "male"
    if re.search(r"[0-9]", low) or not re.search(r"[а-яё]", low):
        return "unknown"
    if low.endswith(("а", "я", "ия", "ья")) and first_token not in MALE_A_NAMES:
        return "female"
    return "male"


def infer_spoken_gender(text: str, last_bot: str = "") -> str:
    t = (text or "").strip()
    if GIRL_CLAIM_RE.search(t):
        return "female"
    if BOY_CLAIM_RE.search(t):
        return "male"
    if ASK_GIRL_RE.search(last_bot or ""):
        if YES_RE.match(t):
            return "female"
        if NO_RE.match(t):
            return "male"
    return ""


def is_hostile(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if TROLL_RE.search(t):
        return True
    if HOSTILE_RE.search(t) and (
        "ты" in t.lower() or "тебе" in t.lower() or "те " in t.lower()
    ):
        return True
    if len(re.findall(r"(?i)бля+|пизд\w*|ху[йяе]\w*|ебан\w*|нихуя|сука", t)) >= 2:
        return True
    return False


def guess_register(gender: str, incoming: str, owner_lines: list[str] | None = None, name: str = "") -> str:
    blob = incoming or ""
    who = name or ""
    if DAD_RE.search(who) or DAD_RE.search(blob):
        return "family"
    if is_hostile(blob):
        return "dry"
    owned = " ".join(owner_lines or [])
    if gender == "female":
        if NSFW_OFFER_RE.search(blob) or CLOSE_RE.search(owned) or CLOSE_RE.search(blob):
            return "close"
        return "soft"
    return "street"


def has_male_address(text: str) -> bool:
    return bool(MALE_ADDRESS_RE.search(text or ""))


def strip_male_address(text: str) -> str:
    cleaned = MALE_ADDRESS_RE.sub(" ", text or "")
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.!?])", r"\1", cleaned)
    return cleaned.strip()


FEMALE_YOU_RE = re.compile(r"(?i)\bсама\b")


def strip_female_you(text: str) -> str:
    return FEMALE_YOU_RE.sub("сам", text or "")


def style_for_register(card: str, register: str) -> str:
    base = (card or "").strip()
    if register in {"soft", "close"}:
        extra = (
            "тепло, можно флирт. если она сама предлагает сиськи/интим — не мораль и не «давай без этого», "
            "коротко согласись или подколи. не пиши что уже скинул своё. не сюсюкай."
            if register == "close"
            else "ровный тон без наездов, коротко"
        )
        overlay = (
            "Это ДЕВУШКА, не пацанский чат. "
            f"{extra}. "
            "Запрещены: бро, братан, мужик, быдло-тон. "
            "Манеру владельца из примеров выше копируй целиком: мат у него обычная часть речи и с девушками тоже, "
            "только как междометие и не в её адрес."
        )
        return f"{base}\n{overlay}".strip()
    if register == "dry":
        overlay = (
            "Его хуесосят или троллят. Ответь коротко и зло, можно матом, попади по его фразе. "
            "Не оправдывайся, не предлагай мир/сон, не говори про бота и что ты живой."
        )
        return f"{base}\n{overlay}".strip()
    if register == "family":
        overlay = (
            "Это отец/родители. Спокойно, по-человечески, без мата, без бро, без «похуй», "
            "без пацанского тона. Можно чуть теплее чем с кентами, но коротко. Не как секретарь. "
            "Манеру длины и просторечия из примеров держи, мат убери."
        )
        return f"{base}\n{overlay}".strip()
    return base or (
        "Коротко, по-свойски. Сленг можно, но не в каждое сообщение. Не копируй одно и то же «бля бро»."
    )


def contact_persona_suffix(
    first_name: str | None,
    username: str | None,
    gender: str,
    register: str = "street",
) -> str:
    name = (first_name or "").strip() or "собеседник"
    if gender == "female":
        line = f"это {name}, девушка. без бро. к себе мужской род."
    elif gender == "male":
        line = f"это {name}, парень. бро не обязательно."
    else:
        line = f"собеседник {name}. пол по речи. ты владелец."
    extra = {
        "soft": "спокойно, без улицы.",
        "close": "близкая, можно теплее если она начинает.",
        "dry": "наезд: коротко въеби по фразе.",
        "family": "отец: спокойно, без мата и бро.",
    }.get(register, "")
    return f"{line} {extra}".strip()


def turn_logic(text: str, register: str = "street", last_bot: str = "") -> str:
    t = (text or "").strip()
    if not t:
        return ""
    bits: list[str] = []
    stacked_joke = t.count("?") >= 2 or bool(re.search(r"(?i)жена|кума", t))
    if GREET_RE.search(t) and not INVITE_RE.search(t) and len(t) < 50 and t.count("?") <= 1 and not stacked_joke:
        bits.append("это привет: коротко здарова/норм, без анкеты.")
    if INVITE_RE.search(t):
        bits.append("зовут в катку/гулять: «ща гляну» или «хз пока», без «зайду», без времени и без работы.")
    if PLAN_RE.search(t):
        bits.append("спрашивают когда/кем работаешь: не выдумывай работу и время, лучше хз.")
    if REMEMBER_RE.search(t):
        bits.append("спрашивают помнишь ли: если в памяти нет, честно не помню, не сочиняй общее прошлое.")
    asked = ("?" in t) or bool(ASK_RE.search(t))
    if asked and not GREET_RE.search(t) and not INVITE_RE.search(t) and not PLAN_RE.search(t):
        bits.append("это вопрос: первым делом суть ответа, не общая болтовня.")
    if stacked_joke:
        bits.append("это подкол/пачка вопросов: подколи в ответ, не анкета.")
    if FAKE_LOVE_RE.match(t) and register != "close":
        bits.append("это рофл про любовь, не романтика: коротко подколи.")
    if "[ответ на" in t:
        bits.append("это реплай на конкретную фразу: отвечай про неё, не про весь чат.")
    if last_bot and "?" in last_bot and len(t) <= 80:
        bits.append("он ответил на твой вопрос: не задавай новый сразу.")
    if re.search(r"(?i)как ты|как дела", t) and GREET_RE.search(t):
        bits.append("тебя спросили как ты: ответь норм/такс, не спрашивай «как ты» в ответ.")
    if HURT_RE.search(t) and register in {"soft", "close"}:
        bits.append("ей плохо: коротко поддержи (жесть/пиздец), без допроса и без «давай позже».")
    elif register in {"soft", "close"} and len(t) > 70:
        bits.append("она написала ситуацию: отреагируй по сути, без нового вопроса.")
    if re.fullmatch(r"(?i)[а-яёa-z]{1,3}\s*[?？!]*", t):
        bits.append("короткая добивка: ответь по последней теме да/нет/ща, не спрашивай «что».")
    if register == "dry" or is_hostile(t):
        bits.append("его ебут: въеби коротко по фразе. не мир, не сон, ни слова бот.")
    elif is_joke_thread(t, register=register):
        bits.append("тупой рофл: держи бит одной фразой, подкалывай, не срывай шутку моралью и не предлагай другую тему.")
    if register == "family":
        bits.append("с отцом: спокойно, можно «норм», без пацанского юмора.")
    if register == "close" and len(t) <= 40:
        bits.append("с близкой: тепло и коротко, можно подкол, не канцелярит.")
    if not bits:
        return ""
    return "Сейчас: " + " ".join(bits)


AUTO_MODES = ("auto", "manual", "paused", "exclude")

FAKE_LOVE_RE = re.compile(r"(?i)^(я\s+тебя\s+люблю|люблю\s+тебя)\s*[)!.]*$")
HURT_RE = re.compile(
    r"(?i)уеба|ударил|орать начал|наркоман|пятн|не приятн|залетела|обидел|плак"
)
SURVEY_RE = re.compile(
    r"(?i)("
    r"как (ты|дела|настроение)(\s+сейчас)?|"
    r"ты как|"
    r"что случилось|что дальше|"
    r"скажи,? что|"
    r"спокойно расскажи|"
    r"давай позже|"
    r"вс[её] ок\?|"
    r"что надо"
    r")"
)
RECIPROCAL_Q_RE = re.compile(
    r"(?i)^(?:а\s+)?(?:ты(?:\s+(?:сам|сама))?(?:\s+как)?|сам(?:а)?(?:\s+как)?|у\s+тебя(?:\s+как)?|как\s+ты)(?:\s+там)?\s*[?)]*$"
)  # короткое встречное «а ты?», «ты как?», «сам как?» — не анкета
KILLJOY_RE = re.compile(
    r"(?i)("
    r"поспим|успокоимся|о ч[её]м-то другом|давай без этого|"
    r"не углубля|другая история|не всегда могу|сдержанност|"
    r"просто поболтаем|что-то другое обсуд|"
    r"бабушк|на минуточку|не уверен.{0,20}про нас|опять на тему|"
    r"давай позже|как настроение|спокойно расскажи|"
    r"понимаю,? давай|вс[её] ок\?"
    r")"
)
DRY_PUNCH = ("ахах ладно", "ну ты и конч", "иди нахуй", "ну и чё")

# Привычки владелец по его реальной истории (19 тыс. сообщений): посылает человека ~1% ответов, с «ну» начинает ~5%.
# Локальная модель делала это в разы чаще, поэтому финальный шаг приводит её к его норме. Сам мат не режем.
AGGRO_OUT_RE = re.compile(
    r"(?i)(иди\s+(на|нах)\w*|\bна\s*хуй\b|нахуй\s+(ты|тебе|иди|тут|здесь)|хуй\s+с\s+(ним|ней|тобой|ними)\b|"
    r"пош[её]л\s+(ты|на)\b|заебал\w*\s+(ты|меня|уже)|завали\b|пиздабол\w*|д[ао]лб[ао][её]б\w*|"
    r"мразь|чмо\b|конч[еа]н\w*|сосал\w*|пидор\w*|гандон\w*|ебал\w*\s+(тебя|тво)|ты\s+хуй\s+несешь|хуй\s+несешь)"
)
MAT_IN_RE = re.compile(r"(?i)(бля+|ху[йяеё]\w*|пизд\w*|еб[ауэ]\w*|ёб\w*|сука|мудак|д[ао]лб[ао][её]б|чмо|конч|нахуй)")
REWRITE_CALM = (
    "Он написал нормально, без наезда. Не посылай его и не груби. Ответь коротко по теме, как другу. "
    "Мат можно только как междометие (бля, пиздец, ахуеть), не в его адрес."
)
NU_OPENER_RE = re.compile(r"(?i)^ну[\s,]+(?=\S+\s+\S)")


def aggro_out_of_context(draft: str, incoming: str, register: str = "street") -> bool:
    """Ответ посылает/оскорбляет, хотя на него не наезжали и сам собеседник не матерился."""
    if not AGGRO_OUT_RE.search(draft or ""):
        return False
    if register == "dry" or is_hostile(incoming) or MAT_IN_RE.search(incoming or ""):
        return False
    return True


def strip_aggro(draft: str) -> str:
    keep = [ln.strip() for ln in re.split(r"(?<=[.!?\n])\s*", draft or "") if ln.strip() and not AGGRO_OUT_RE.search(ln)]
    return " ".join(keep).strip()


def strip_nu_opener(draft: str) -> str:
    """Убирает навязчивое «ну …» в начале; в 1 случае из 8 оставляет (у владелец ~5%). Решение стабильно для текста."""
    text = (draft or "").strip()
    if not NU_OPENER_RE.match(text):
        return text
    if zlib.crc32(text.lower().encode("utf-8")) % 8 == 0:
        return text
    rest = NU_OPENER_RE.sub("", text, count=1).strip()
    if not rest:
        return text
    return rest[:1].upper() + rest[1:] if text[:1].isupper() else rest


REWRITE_NOT_INVITE = "Он не звал играть и ничего не просил сделать. Ответь именно на его сообщение, коротко, не словами «ща гляну»."
GLANU_RE = re.compile(r"(?i)^\W*(ща|щас)\s+гляну\W*$")


def thin_filler_mat(draft: str, incoming: str = "") -> str:
    """Модель вставляет «бля» вдвое чаще владелец (20% ответов против 11%). Если он сам не матерился, у половины
    таких ответов (стабильно по тексту) убираем вставное «бля». Остальной мат и ответ из одного «бля» не трогаем."""
    text = (draft or "").strip()
    if not text or MAT_IN_RE.search(incoming or ""):
        return text
    if zlib.crc32(text.lower().encode("utf-8")) % 2:
        return text
    words = text.split()
    kept = [w for w in words if not re.fullmatch(r"(?i)бля+[,!.]?", w)]
    if not kept or len(kept) == len(words):
        return text
    cleaned = re.sub(r"\s+([,.!?])", lambda m: m.group(1), " ".join(kept)).strip(" ,")
    if not cleaned:
        return text
    return cleaned[:1].upper() + cleaned[1:] if text[:1].isupper() else cleaned


REWRITE_NOT_EMPTY = "Ответь коротко и по-человечески, одной фразой по теме, без повторения его слов."
REWRITE_NO_ECHO = "Не повторяй его слова. Ответь по сути, коротко, своими словами."
REWRITE_NO_REPEAT = "Ты это уже писал. Ответь именно на последнее сообщение, по его смыслу, другими словами."


_ECHO_OK = {"норм", "ага", "угу", "лол", "ахах", "ахаха", "блин", "бля", "понял", "ясно", "окей", "давай", "конечно", "реально", "согл"}


def word_echo(draft: str, incoming: str) -> bool:
    """Короткий ответ из его же слов: «ну дома» -> «Дома», «нейронка сделала» -> «Нейронка?», «через гпт» -> «Гпт»."""
    words = re.findall(r"[a-zа-яё]+", (draft or "").lower())
    if not words or len(words) > 3:
        return False
    stems = {w[:4] for w in re.findall(r"[a-zа-яё]{3,}", (incoming or "").lower())}
    content = [w for w in words if len(w) >= 3 and w not in _ECHO_OK]
    return bool(content) and len(content) == len([w for w in words if len(w) >= 3]) and all(w[:4] in stems for w in content)


def _same_text(a: str, b: str) -> bool:
    norm = lambda t: re.sub(r"[\W_]+", " ", (t or "").lower()).strip()
    return bool(norm(a)) and norm(a) == norm(b)


def finalize_style(
    draft: str,
    incoming: str,
    register: str = "street",
    regen: Callable[[str], str] | None = None,
    recent: list[str] | None = None,
) -> str:
    """Последний шаг. Не посылать не по делу, не отвечать пусто, эхом и своим же прошлым ответом (по одной перегенерации),
    не лепить «ну» в каждую реплику, не оставлять обрывков вроде «, ща гляну». regen(подсказка) -> новый чистый ответ.
    recent: его последние реплики в этом чате («Норм, всё как обычно» дважды подряд на разные сообщения)."""

    def retry(hint: str, current: str) -> str:
        if regen is None:
            return current
        try:
            return regen(hint) or current
        except Exception:  # noqa: BLE001 — перегенерация вторична
            return current

    out = (draft or "").strip()
    if aggro_out_of_context(out, incoming, register):
        out = retry(REWRITE_CALM, out)
        if aggro_out_of_context(out, incoming, register):
            out = strip_aggro(out) or "хз"
    if not re.search(r"[^\W\d_]", out):
        out = retry(REWRITE_NOT_EMPTY, out)
    elif (_same_text(out, incoming) and len(out) > 3) or word_echo(out, incoming):
        out = retry(REWRITE_NO_ECHO, out)
    elif GLANU_RE.match(out) and not INVITE_RE.search(incoming or ""):
        out = retry(REWRITE_NOT_INVITE, out)
    elif len(out) > 3 and any(_same_text(out, r) for r in (recent or [])[-4:]):
        out = retry(REWRITE_NO_REPEAT, out)
    out = re.sub(r"^[\s,;:.\-–—]+", "", out).strip()
    out = re.sub(r"(?<!\.)\.$", "", out)  # точку в конце он не ставит, многоточие оставляем
    return strip_nu_opener(thin_filler_mat(out, incoming))


def is_joke_thread(text: str, recent_user: list[str] | None = None, register: str = "street") -> bool:
    t = (text or "").strip()
    if register == "dry" or is_hostile(t) or FAKE_LOVE_RE.match(t):
        return True
    lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
    if len(lines) >= 3 and all(len(x) <= 36 for x in lines):
        return True
    return False


GREETING_ONLY_RE = re.compile(r"(?i)^(привет(ик)?|прив|хай|ку|здарова|дарова|здорово|здравствуй(те)?|добрый день|доброе утро)[\s!.)]*$")


def strip_echo(draft: str, incoming: str) -> str:
    inc = (incoming or "").strip()
    d = (draft or "").strip()
    if not d:
        return d
    first_in = inc.splitlines()[-1].strip() if inc else ""
    if GREETING_ONLY_RE.match(first_in):
        return d  # «привет» в ответ на «привет» — как раз по-человечески (у владелец так в трети случаев)
    if 1 <= len(first_in) <= 8 and d.lower().startswith(first_in.lower()):
        rest = d[len(first_in):].lstrip(" ,.-!?")
        if rest:
            return rest
    return d


def strip_killjoy(text: str) -> str:
    lines = []
    for ln in (text or "").splitlines():
        s = ln.strip()
        if not s or KILLJOY_RE.search(s):
            continue
        lines.append(s)
    return "\n".join(lines).strip()


PUSHBACK_RE = re.compile(
    r"(?i)(?:че|чё|что|чего)\s+(?:ты\s+)?(?:там\s+)?(?:несеш|несёш|мелеш|городиш|за\s+(?:бред|дичь|хрень|ерунд|муть|фигн))|не\s+неси|ты\s+че\s+(?:офигел|охуел|дура|совсем)"
)


def strip_pushback(draft: str, register: str = "") -> str:
    """Подруге/близкому «че ты несёшь», «че за бред» на шутку или подкол не говорим: модель игнорирует правило в промпте."""
    if register not in {"soft", "close"}:
        return draft
    lines = [ln.strip() for ln in (draft or "").splitlines() if ln.strip()]
    keep = [ln for ln in lines if not PUSHBACK_RE.search(ln)]
    if len(keep) == len(lines):
        return draft
    return "\n".join(keep) or "ахах"


FILLER_BUBBLE_RE = re.compile(
    r"(?i)^(?:ну\s+)?(?:бывает|жиза|жесть\s+конечно|по\s+факту|типа\s+того|типа\s+да|это\s+база|база)\s*[.!)]*$"
)


def strip_filler_bubbles(draft: str) -> str:
    """Пустые заглушки («ну бывает», «типа того») убираем, если рядом есть другое сообщение; одну целиком не трогаем."""
    lines = [ln.strip() for ln in (draft or "").splitlines() if ln.strip()]
    if len(lines) < 2:
        return draft
    keep = [ln for ln in lines if not FILLER_BUBBLE_RE.match(ln)]
    return "\n".join(keep) if keep else draft


LOWERCASE_OK_REGISTERS = {"soft", "close", "street"}
LOWERCASE_FIRST_WORDS = {
    "ну", "да", "не", "нет", "а", "и", "но", "ща", "хз", "ахах", "ахаха", "хаха", "че", "чё", "как", "что", "где",
    "тоже", "вроде", "типа", "короче", "ладно", "ок", "окей", "блин", "бля", "жесть", "кстати", "просто", "мб",
    "наверное", "понял", "норм", "да,", "ну,", "ага", "угу", "щас", "сейчас", "тогда", "потом", "вообще",
}
LOWERCASE_SHARE = 0.35  # у владелец ~32% реплик с маленькой буквы; берём только слова из списка, имена и «Я» не трогаем


def casual_lowercase(draft: str, register: str = "") -> str:
    """Часть коротких реплик в неформальных чатах начинаем с маленькой буквы, как пишет владелец. Выбор стабилен для одного текста."""
    if register not in LOWERCASE_OK_REGISTERS:
        return draft
    out: list[str] = []
    changed = False
    for ln in (draft or "").splitlines():
        s = ln.strip()
        first = re.split(r"[\s,.!?…]+", s, maxsplit=1)[0].lower() if s else ""
        if (
            s
            and s[0].isupper()
            and first in LOWERCASE_FIRST_WORDS
            and len(s) <= 60
            and (sum(ord(ch) for ch in s) % 100) < int(LOWERCASE_SHARE * 100)
        ):
            s = s[0].lower() + s[1:]
            changed = True
        out.append(s)
    return "\n".join(out) if changed else draft


def drop_survey(draft: str, *, incoming: str = "", last_bot: str = "", recent: list[str] | None = None) -> str:
    text = (draft or "").strip()
    if not text:
        return text
    asked_back = bool(re.search(r"(?i)как ты|как дела", incoming or ""))
    they_answered = bool(last_bot and ("?" in last_bot or re.search(r"(?i)как (ты|дела)", last_bot or "")))
    hurt = bool(HURT_RE.search(incoming or ""))
    recent_q = any(re.search(r"(?i)как ты|ты как|что случилось", r or "") for r in (recent or [])[-3:])
    if not (asked_back or they_answered or hurt or recent_q or SURVEY_RE.search(text)):
        return text
    # «как дела?» → «норм / ты как?»: владелец спрашивает в ответ почти в половине таких случаев. Пускаем одно короткое
    # встречное «ты как?», если спросили сначала его, а он ещё не спрашивал, иначе опять допрос.
    greeted = bool(GREETING_ONLY_RE.match((incoming or "").strip().splitlines()[-1].strip())) if (incoming or "").strip() else False
    reciprocal_ok = (asked_back or greeted) and not they_answered and not recent_q and not hurt
    keep: list[str] = []
    for ln in text.splitlines():
        s = ln.strip()
        if not s:
            continue
        if reciprocal_ok and RECIPROCAL_Q_RE.match(s) and not KILLJOY_RE.search(s):
            reciprocal_ok = False
            keep.append(s)
            continue
        if "?" in s or SURVEY_RE.search(s) or KILLJOY_RE.search(s):
            continue
        keep.append(s)
    out = "\n".join(keep).strip()
    if out:
        return out
    if hurt:
        return "жесть"
    return text.splitlines()[0].split("?")[0].strip() or text


def dry_punch() -> str:
    return random.choice(list(DRY_PUNCH))


INVENT_RE = re.compile(
    r"(?i)("
    r"курьер|после работы|жду тебя|"
    r"смена законч|догоняю|последние заказ|"
    r"не могу прийти|договорились|"
    r"пойти посп|не могу поспать|просто зной|"
    r"пиздец жарко|градусник|охладит|"
    r"том самом месте|не знаешь куда|"
    r"просто пошумим|гоу трубо|"
    r"друг друга слышать|"
    r"щас я зайду|пригласил|"
    r"подожди плиз|давай поболтаем"
    r")"
)
HEAT_RE = re.compile(r"(?i)жар|зной|градусник|охладит|кондер")


def strip_invented(draft: str, incoming: str = "") -> str:
    text = (draft or "").strip()
    ask = incoming or ""
    if re.search(r"(?i)кем работа|чем занима|кто ты по", ask) and INVENT_RE.search(text):
        return "съемками и своими проектами"
    invite = bool(
        INVITE_RE.search(ask)
        or re.search(r"(?i)рейтинг|будем|приглашай|ты все|во сколько|когда смож", ask)
    )
    if invite and (
        INVENT_RE.search(text)
        or re.search(r"(?i)зайду|пригласил|пошли|погоняем|жду", text)
    ):
        return "ща гляну"
    if not text:
        return text
    if HEAT_RE.search(text) and not HEAT_RE.search(ask):
        keep = [ln.strip() for ln in text.splitlines() if ln.strip() and not HEAT_RE.search(ln)]
        text = "\n".join(keep).strip()
        if not text:
            return "хз"
    if INVENT_RE.search(text):
        keep = [ln.strip() for ln in text.splitlines() if ln.strip() and not INVENT_RE.search(ln)]
        text = "\n".join(keep).strip() or ("ща гляну" if invite else "хз")
    return text

NEEDS_OWNER_RE = re.compile(
    r"("
    r"\b(оплат|перевод|деньг|долг|займ|кредит|счёт|счет|invoice|payment|paypal|bitcoin|usdt|iban)\w*"
    r"|\b(парол|password|токен|token|seed phrase|cvv|паспорт|снилс)\w*"
    r"|\b(договор|контракт|nda|юридическ|доверенност)\w*"
    r"|\b(встречу|созвон|совещание|подпиш)\w*"
    r"|подтверд\w+\s+(оплат|перевод|сделк)"
    r")",
    re.IGNORECASE,
)

LETTER_RE = re.compile(r"[^\W\d_]", re.UNICODE)
EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002700-\U000027BF"
    "\U00002600-\U000026FF"
    "\U0001F1E0-\U0001F1FF"
    "]+",
    re.UNICODE,
)
BAD_REPLY_RE = re.compile(
    r"("
    r"помочь вам|больше текста|чем могу помочь|how can i help|"
    r"языков(ая|ой)\s+модел|я\s+(ии|бот|ассистент)|as an ai|"
    r"autoreply ai assistant|ollama|qwen2|я нейросет|"
    r"spiracy|give me more|"
    r"давай (лучше )?посп|давай успоко|что-то спокойн|давай обсуд|"
    r"я (тут )?живой|я не бот|вертись с ботом|не надо ссориться|"
    r"классный день|по-своему в норме|"
    r"давай без этого|я не скидываю|не всегда могу|"
    r"другая история|о ч[её]м-то другом|лучше пока|"
    r"как настроение|спокойно расскажи|давай позже"
    r")",
    re.IGNORECASE,
)
LEAK_RE = re.compile(
    r"("
    r"не вручную|вручную\s+(не\s+)?(слал|отправил|писал)|"
    r"само\s+(пришло|ушло|отправил)|"
    r"автоответ|автоматическ|автопилот|"
    r"это\s+бот|я\s+бот|я\s+ии|нейросет|"
    r"я (тут )?живой|я не бот|с ботом|"
    r"бот\s+отправил|система\s+отправил|"
    r"не я (это )?писал|ai assistant|"
    r"память дыряв|дырявая память|"
    r"образцы твоей манеры|отвечал на похожее|реально отвечае\w+ на похож|реально отвечал в похож\w+ ситуац\w+|"
    r"длин\w+,? тон\w* и словечк|не содержание|"
    r"копируй мане|системн\w+ (промпт|инструкц)"
    r")",
    re.IGNORECASE,
)
REWRITE_NO_LEAK = (
    "Перепиши коротко, как в личке. "
    "Ни слова бот, ИИ, живой, автомат. Если его ебут: въеби по фразе, не предлагай спать."
)


def connection_can_reply(conn: dict[str, Any] | None) -> bool:
    if not conn:
        return False
    if "is_enabled" in conn and not conn.get("is_enabled"):
        return False
    rights = conn.get("rights") or {}
    if isinstance(rights, str):
        try:
            import json

            rights = json.loads(rights)
        except Exception:
            rights = {}
    if "can_reply" in conn and not conn.get("can_reply"):
        return False
    if isinstance(rights, dict) and "can_reply" in rights and not rights.get("can_reply"):
        return False
    return True


def is_ai_echo(message: dict[str, Any], bot_id: int) -> bool:
    if message.get("sender_business_bot"):
        return True
    sender = message.get("from") or {}
    if sender.get("id") == bot_id:
        return True
    return False


def is_owner_outgoing(message: dict[str, Any], owner_id: int) -> bool:
    if not owner_id:
        return False
    sender = message.get("from") or {}
    return int(sender.get("id") or 0) == int(owner_id)


def needs_owner(text: str) -> bool:
    if not text:
        return False
    return bool(NEEDS_OWNER_RE.search(text))


SILENCE_RE = re.compile(
    r"(?i)^\s*(не пиши мне|не пиши больше|не отвечай( мне)?|заткнись|отстань|"
    r"молч[иь]|забей|замолчи|не пиши)\s*[.!\u2026]*$"
)


def wants_silence(text: str) -> bool:
    t = (text or "").strip()
    t = re.sub(r"^\[.*?\]\s*", "", t)
    t = t.replace("[переслали] ", "")
    return bool(SILENCE_RE.match(t.strip()))


BOT_PROBE_RE = re.compile(
    r"(?i)("
    r"ты (что,?\s+)?(бот|робот|ии\b|нейросет|chatgpt|гпт|автоответчик)|"
    r"это бот\b|ты живой\b|ты реальн|с нейросет|"
    r"ботяр|ботлан|"
    r"(^|[,.\s])бот[,.\s!?]*$"
    r")"
)


def is_bot_probe(text: str) -> bool:
    t = re.sub(r"^\[.*?\]\s*", "", (text or "").strip())
    if len(t) > 160:
        return False
    return bool(BOT_PROBE_RE.search(t))


# A real question ("ты бот?", "это нейросеть?"), as opposed to banter/insult ("ботяра", "Мама твоя, бот").
# A real question is never answered by the twin: it would have to lie or confess, so the owner answers himself.
SINCERE_BOT_Q_RE = re.compile(
    r"(?i)("
    r"ты (что,?\s+)?(правда |реально |точно |вообще |случайно )?(не )?(бот|робот|ии\b|нейросет|нейронк|chatgpt|гпт|автоответчик)|"
    r"это бот\b|это (ты|он) или (бот|ии|нейросет)|ты реальн|с нейросет|ты человек|я (сейчас )?(с|говорю с) (ботом|ии|нейросет)"
    r")"
)
THIS_IS_BOT_RE = re.compile(r"(?i)\bэто\s+(бот|ии|робот|нейросет\w*|нейронк\w*|автоответчик)\b")


def is_sincere_bot_question(text: str) -> bool:
    t = re.sub(r"^\[.*?\]\s*", "", (text or "").strip())
    if len(t) > 160:
        return False
    if SINCERE_BOT_Q_RE.search(t):
        return True
    return "?" in t and bool(THIS_IS_BOT_RE.search(t))


def bot_denial(register: str = "street") -> str:
    """Banter only ("ботяра"): a neutral brush-off that neither claims to be human nor admits anything."""
    if register in {"close", "soft"}:
        return random.choice(["ахах", "ты чего)", "ну ты даёшь)"])
    return random.choice(["ахах", "ну такое", "ты че"])


PING_RE = re.compile(
    r"(?i)^\s*(ты тут|ау+|слыш(ишь)?|ал+о+|йоу ты тут|есть\?)\s*[?!.]*\s*$"
)


def is_ping(text: str) -> bool:
    t = re.sub(r"^\[.*?\]\s*", "", (text or "").strip())
    return bool(PING_RE.match(t))


def ping_reply(register: str = "street") -> str:
    hour = datetime.now().hour
    if register in {"close", "soft"}:
        if hour < 7:
            return random.choice(["да, ещё тут", "не сплю)", "а"])
        return random.choice(["да)", "тут", "а", "угу"])
    if register == "family":
        return random.choice(["да, тут", "ало", "да"])
    if hour < 7:
        return random.choice(["да", "тут ещё"])
    return random.choice(["да", "тут", "а", "йо"])


LONE_Q_RE = re.compile(r"^[?？]{1,6}$")


def is_lone_question(text: str) -> bool:
    t = re.sub(r"^\[.*?\]\s*", "", (text or "").strip())
    return bool(LONE_Q_RE.match(t))


def lone_q_reply(register: str = "street") -> str:
    if register in {"close", "soft"}:
        return random.choice(["че)", "мм?", "а)"])
    if register == "family":
        return "а?"
    return random.choice(["а", "че"])


def is_stale_message(message: dict[str, Any] | None, now: float | None = None, max_age: float = 180.0) -> bool:
    if not message:
        return False
    d = int(message.get("date") or 0)
    if d < 1_000_000_000:
        return False
    now = now if now is not None else time.time()
    return (now - d) > max_age


def letter_count(text: str) -> int:
    return len(LETTER_RE.findall(text or ""))


def emoji_count(text: str) -> int:
    if not text:
        return 0
    return len(EMOJI_RE.findall(text))


def is_low_content(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return True
    if "?" in t or "？" in t:
        return False
    if re.fullmatch(r"\+?\d{1,4}", t):
        return False
    if re.fullmatch(r"[а-яёa-z]{1,3}", t, re.I):
        return False
    return letter_count(t) < 2


LAUGH_ONLY_RE = re.compile(
    r"^(?=.*(?:ха|ах|лол|кек|пхх|аза))[ахахahлолкекпxyы\s!.,)(1]+$",
    re.IGNORECASE,
)
ACK_ONLY_RE = re.compile(
    r"^(ок|окай|ok|лан|ладно|угу|ага|ясн|пон|понял|ммм?|хз|мда)\s*[).!]*$",
    re.IGNORECASE,
)
HYPE_ONLY_RE = re.compile(
    r"^(газ|огонь|имба|супер|красава|жиза|ого+|вау|nice|nz|бомба)(?:\s+\1)*\s*[)!.]*$",
    re.IGNORECASE,
)


def is_laugh_only(text: str) -> bool:
    t = (text or "").strip()
    if len(t) < 2:
        return False
    return bool(LAUGH_ONLY_RE.match(t))


def laugh_reply(register: str = "street") -> str | None:
    if register in {"close", "soft"}:
        return random.choice(["ахах", "че ржешь", "пхх", "лол ты че"])
    return None


STICKER_LAUGH = frozenset("😂🤣😆😹😁😄😅😀😃")
STICKER_LOVE = frozenset("❤🥰😍😘💋😻💕💗💖💘😚🤗💓😽")
STICKER_SAD = frozenset("😢😭🥺😔😞😿😩😫🥲")


def sticker_answer(emoji: str | None, register: str = "street") -> tuple[str, str]:
    """Что делать со стикером, который бот не видит: ('text', ответ) | ('sticker', эмодзи) | ('llm', '') | ('skip', '').

    Реакции в бизнес-чатах Bot API не поддерживает, поэтому «реакция» = молчание. Случайный стикер
    не шлём никогда: он почти всегда не к месту. Единственное, что известно про стикер, — его эмодзи.
    """
    e = (emoji or "").replace("️", "").strip()
    if not e:
        return ("skip", "") if register in {"dry", "family"} else ("llm", "")
    if e in STICKER_LAUGH:
        if register in {"dry", "family"}:
            return "skip", ""
        return "text", random.choice(["ахах", "ахахах", "хах", "пхпх", "ахаха"])
    if e in STICKER_LOVE:
        if register in {"close", "soft"}:
            return "text", random.choice(["🥰", "😘", "🥰"])
        return "skip", ""
    if e in STICKER_SAD:
        return "llm", ""
    if e == "👋":
        return ("sticker", e) if random.random() < 0.5 else ("text", "привет")
    # Молчание на стикер выглядит как «бот сломался»: пусть ответит модель по эмодзи и истории.
    return ("skip", "") if register in {"dry", "family"} else ("llm", "")


def photo_reaction(register: str, text: str = "") -> str:
    blob = text or ""
    if register in {"close", "soft"} and (NSFW_OFFER_RE.search(blob) or CLOSE_RE.search(blob)):
        return "🔥"
    return "👍"


def is_ack_only(text: str) -> bool:
    return bool(ACK_ONLY_RE.match((text or "").strip()))


def is_hype_only(text: str) -> bool:
    return bool(HYPE_ONLY_RE.match((text or "").strip()))


def clock_hint(now: datetime | None = None) -> str:
    now = now or datetime.now()
    hour = now.hour
    if hour < 6:
        slot = "ночь, люди спят"
    elif hour < 12:
        slot = "утро"
    elif hour < 18:
        slot = "день"
    else:
        slot = "вечер"
    return f"сейчас {now.strftime('%H:%M')}. не предлагай спать, не пиши который час и не отмазывайся занятостью без повода."


ROLE_PREFIX_RE = re.compile(r"(?i)^(autoreply|owner|я|бот)\s*[:\-—]\s+")
THEY_PREFIX_RE = re.compile(r"(?i)^они\s*:\s+")  # метка собеседника из сводки диалога («я: … / они: …»)
LIST_MARK_RE = re.compile(r"^\s*(?:\d+[.)]|[-*•])\s+")
THINK_BLOCK_RE = re.compile(r"<think>[\s\S]*?</think>", re.I)
INTERNAL_TAG_RE = re.compile(
    r"\[(?:"
    r"фото|кружок|гиф|видео|стикер[^\]]*|картинка|голосовое|"
    r"файл[^\]]*|геолокация|место[^\]]*|опрос[^\]]*|контакт[^\]]*|"
    r"переслали|голос в видео:[^\]]*|ответ на[^\]]*|"
    r"простыня[^\]]*|дальше обрезал[^\]]*|факт\)[^\]]*"
    r")\]",
    re.IGNORECASE,
)


def sanitize_reply(text: str, max_chars: int = 520, max_lines: int = 6) -> str:
    raw = (text or "").strip().strip('"').strip("'").strip()
    if not raw:
        return ""
    raw = THINK_BLOCK_RE.sub("", raw).strip()
    raw = re.sub(r"(?i)(?<![\w/])/(?:no_)?think\b", "", raw).strip()
    if "\n" not in raw:
        # в примерах отдельные сообщения разделены « / »: если модель так и ответила, это пачка пузырей
        raw = re.sub(r"\s+/\s+", "\n", raw)
    raw = re.sub(r"\s*[—–]\s*", ", ", raw)
    raw = re.sub(r"\s+-\s+", ", ", raw)
    raw = re.sub(r"\s+,", ",", raw)
    raw = re.sub(r",\s+", ", ", raw)
    raw = re.sub(r"```[\s\S]*?```", " ", raw)
    raw = re.sub(r"https?://t\.me/\S+", "", raw)
    lines: list[str] = []
    for ln in raw.splitlines():
        ln = ln.strip().replace("**", "").replace("__", "").replace("`", "")
        ln = ROLE_PREFIX_RE.sub("", ln)
        ln = THEY_PREFIX_RE.sub("", ln)
        ln = LIST_MARK_RE.sub("", ln)
        ln = INTERNAL_TAG_RE.sub("", ln).strip()
        if ln.startswith("[простыня") or ln.startswith("[дальше обрезал"):
            continue
        if ln:
            lines.append(ln)
    raw = "\n".join(lines[:max_lines])
    if len(raw) > max_chars:
        raw = raw[:max_chars].rsplit(" ", 1)[0].strip()
    return raw


def is_leak_reply(text: str) -> bool:
    return bool(LEAK_RE.search(text or ""))


def is_bad_reply(text: str) -> bool:
    cleaned = (text or "").strip()
    if letter_count(cleaned) < 2:
        return True
    if BAD_REPLY_RE.search(cleaned):
        return True
    if is_leak_reply(cleaned):
        return True
    if emoji_count(cleaned) > 6:
        return True
    if len(cleaned) > 500:
        return True
    return False


def business_decision(
    *,
    global_auto: bool,
    auto_mode: str,
    excluded: bool,
    pause_until: float,
    now: float,
    is_echo: bool,
    is_owner_msg: bool,
    conn_ok: bool,
) -> str:
    """Return action key: reply | takeover | skip_* """
    if is_echo:
        return "skip_echo"
    if is_owner_msg:
        return "takeover"
    if not conn_ok:
        return "skip_no_connection"
    if excluded or auto_mode == "exclude":
        return "skip_excluded"
    if auto_mode == "paused":
        return "skip_paused"
    if auto_mode == "manual":
        return "skip_manual"
    if not global_auto:
        return "skip_global_off"
    if pause_until and now < float(pause_until):
        return "skip_takeover_window"
    return "reply"
