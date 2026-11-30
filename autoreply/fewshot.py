from __future__ import annotations

"""Живые примеры для промпта автоответчика.

Берёт из data/twin_examples.jsonl (экспорт переписок владелец) реплики, которыми он
реально отвечал на похожие сообщения, и отдаёт компактным блоком для system prompt.
Локальной модели так проще поймать длину, словечки и тон, чем из описания стиля.

Быстро: признаки считаются один раз при загрузке, поиск по ~7 тыс. строк ~десятки мс.
Если файла нет, блок пустой и бот работает как раньше.
"""

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from .business import BAD_REPLY_RE, HEAT_RE, INVENT_RE, KILLJOY_RE, LEAK_RE
from .twin.retrieval import _STOP, _tokens, _trigrams, intent_tag

_URL_RE = re.compile(r"(?i)https?://|www\.|t\.me/|@\w{3,}")
_DIGITS_RE = re.compile(r"\d{5,}")
_MEDIA_RE = re.compile(r"\[(фото|видео|кружок|гиф|стикер|голос|аудио|файл|картин|геолок|место|опрос|контакт|переслан)", re.I)
_FAMILY_RE = re.compile(r"(?i)\b(бат[яеьюи]?|пап[аыеу]?|отец|мам[аыеу]?|мать)\b")


# «Привет машка»: приветствие с чужим именем модель копирует кому попало
_GREET_NAME_RE = re.compile(
    r"(?i)^(привет|здарова|здаров|хай|ку|прив)[,!\s]+"
    r"(?!привет|здаров|прив|хай|ку\b|бро|брат|как|ты|ну|че|чё|тоже|народ|всем|чел)[а-яёa-z]+\W*$"
)


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _bubbled(reply: str) -> str:
    """Реплика с сохранёнными границами сообщений (по одному на строку), пробелы внутри пузыря схлопнуты."""
    return "\n".join(_norm(b) for b in (reply or "").splitlines() if b.strip())


@dataclass
class _Ex:
    context: str
    reply: str
    contact: str
    tag: str
    last: str
    tokens: frozenset
    content: frozenset
    grams: frozenset
    mat: bool
    cgender: str = ""  # пол собеседника в том диалоге: female / male / "" (по его же «я ...ла / ...л»)
    formal: bool = False  # деловой/клиентский собеседник («добрый день», «вам»): тон не для друзей
    work: bool = False  # реплика про работу/заказы: к дружескому чату не подходит


# «я заебалась» / «я устал»: пол собеседника по его собственным глаголам прошедшего времени
_FEM_SELF_RE = re.compile(r"(?i)\bя\s+(?:\w+\s+){0,2}?\w{2,}(?:ла|лась)\b")
_MASC_SELF_RE = re.compile(r"(?i)\bя\s+(?:\w+\s+){0,2}?\w{2,}(?:л|лся)\b")
_FORMAL_RE = re.compile(r"(?i)\b(здравствуйте|добрый (день|вечер|утро)|вам|вас|ваш\w*|пожалуйста|благодарю|уважаем\w*)\b")
_WORK_RE = re.compile(
    r"(?i)портфолио|обратн\w+ связ|заказ\w*|оплат\w*|договор\w*|клиент\w*|правк\w*|макет\w*|\bтз\b|"
    r"дедлайн|гонорар|прайс|бриф|смет\w*|реквизит\w*|налог\w*|сертификат"
)


_MAT_RE = re.compile(r"(?i)(бля|хуй|хуе|хуё|пизд|ебан|ебат|ёб|еб[ау]|сука|нахуй|пиздец|залуп|мудак|говн)")


class FewShot:
    def __init__(self, data_dir: Path | str, *, max_reply: int = 140, max_context: int = 180):
        self.path = Path(data_dir) / "twin_examples.jsonl"
        self.max_reply = max_reply
        self.max_context = max_context
        self._items: list[_Ex] = []
        self._loaded = False
        self._lock = threading.Lock()

    # ----- загрузка -----
    def _load(self) -> None:
        with self._lock:
            if self._loaded:
                return
            self._loaded = True
            if not self.path.exists():
                return
            seen: set[tuple[str, str]] = set()
            fem: dict[str, int] = {}
            masc: dict[str, int] = {}
            formal_n: dict[str, int] = {}
            total_n: dict[str, int] = {}
            for line in self.path.read_text(encoding="utf-8", errors="replace").splitlines():
                if not line.strip():
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                ctx = d.get("context") or ""
                if isinstance(ctx, list):
                    ctx = " / ".join(str(c) for c in ctx[-2:])
                reply = d.get("reply") or ""
                if isinstance(reply, list):
                    reply = "\n".join(str(r) for r in reply)
                ctx, reply = _norm(str(ctx)), str(reply).strip()
                who = _norm(str(d.get("contact_key") or "")).lower()
                fem[who] = fem.get(who, 0) + len(_FEM_SELF_RE.findall(ctx))
                masc[who] = masc.get(who, 0) + len(_MASC_SELF_RE.findall(ctx))
                total_n[who] = total_n.get(who, 0) + 1
                formal_n[who] = formal_n.get(who, 0) + (1 if _FORMAL_RE.search(reply) else 0)
                if not self._usable(ctx, reply):
                    continue
                key = (ctx.lower()[:60], _norm(reply).lower()[:60])
                if key in seen:
                    continue
                seen.add(key)
                contact = _norm(str(d.get("contact_key") or "")).lower()
                if self._names_contact(reply, contact):
                    continue
                last = ctx.rsplit(" / ", 1)[-1].strip()
                toks = frozenset(_tokens(last))
                self._items.append(
                    _Ex(
                        context=ctx,
                        reply=reply,
                        contact=contact,
                        tag=intent_tag(last),
                        last=last,
                        tokens=toks,
                        content=frozenset(w for w in toks if w not in _STOP and len(w) > 2),
                        grams=frozenset(_trigrams(last)),
                        mat=bool(_MAT_RE.search(reply)),
                        work=bool(_WORK_RE.search(reply) or _WORK_RE.search(ctx)),
                    )
                )
            for ex in self._items:
                f, m = fem.get(ex.contact, 0), masc.get(ex.contact, 0)
                if f >= 3 and f >= 2 * m:
                    ex.cgender = "female"
                elif m >= 3 and m >= 2 * f:
                    ex.cgender = "male"
                n = total_n.get(ex.contact, 0)
                ex.formal = n >= 20 and formal_n.get(ex.contact, 0) / n >= 0.12

    @staticmethod
    def _names_contact(reply: str, contact: str) -> bool:
        """В реплике имя собеседника (имя из чата): в чужой диалог оно не переносится."""
        first = contact.split(" ")[0] if contact else ""
        if len(first) >= 4:
            for tok in re.findall(r"[а-яёa-z]{4,}", reply.lower()):
                if tok[:3] == first[:3]:
                    return True
        return bool(_GREET_NAME_RE.match(_norm(reply)))

    def _usable(self, ctx: str, reply: str) -> bool:
        if not ctx or not reply:
            return False
        if len(ctx) > self.max_context:
            return False
        flat = _norm(reply)
        # до 4 пузырей: у владелец треть ответов — 3 сообщения и больше, с одними двухпузырными бот учит короче, чем он пишет
        if len(flat) > self.max_reply or reply.count("\n") > 3:
            return False
        if _URL_RE.search(reply) or _DIGITS_RE.search(reply) or _MEDIA_RE.search(reply) or _MEDIA_RE.search(ctx):
            return False
        if not re.search(r"[а-яёa-z]", flat, re.I):
            return False
        # то, что сам бот запрещает говорить, в образцы не берём
        if BAD_REPLY_RE.search(flat) or KILLJOY_RE.search(flat) or LEAK_RE.search(flat):
            return False
        if HEAT_RE.search(flat) or INVENT_RE.search(flat):
            return False
        # реплика, которая почти повторяет вопрос, ничему не учит
        last = ctx.rsplit(" / ", 1)[-1]
        if len(flat) > 6 and flat.lower().strip("?!. ") == last.lower().strip("?!. "):
            return False
        return True

    def sample(self, n: int = 7, *, min_len: int = 6, max_len: int = 40, mat_share: float = 0.15) -> list[str]:
        """Стабильная (не случайная) выборка настоящих коротких реплик владелец для карточки стиля."""
        import zlib

        self._load()
        pool = [e for e in self._items if min_len <= len(_norm(e.reply)) <= max_len and "\n" not in e.reply]
        pool.sort(key=lambda e: zlib.crc32(_norm(e.reply).lower().encode("utf-8")))
        want_mat = max(1, round(n * mat_share))
        out: list[str] = []
        seen: set[str] = set()
        for want in (True, False):
            for e in pool:
                if e.mat != want:
                    continue
                key = _norm(e.reply).lower()
                if key in seen:
                    continue
                seen.add(key)
                out.append(_norm(e.reply))
                if (want and len(out) >= want_mat) or len(out) >= n:
                    break
            if len(out) >= n:
                break
        return out[:n]

    def warm(self) -> int:
        """Загрузить заранее (при старте), чтобы первый ответ не ждал чтения файла."""
        self._load()
        return len(self._items)

    def __len__(self) -> int:
        self._load()
        return len(self._items)

    # ----- поиск -----
    def search(
        self,
        query: str,
        *,
        contact: str = "",
        k: int = 4,
        floor: float = 0.10,
        avoid_mat: bool = False,
        exclude_replies: set[str] | None = None,
        gender: str = "",
        fill: bool = False,
    ) -> list[tuple[str, str]]:
        """Похожие ситуации из реальной переписки владелец.

        Совпадение слов само по себе вводит в заблуждение («связь» → клиентский «обратную связь по портфолио»),
        поэтому учитываем «круг»: пол собеседника в том диалоге, деловой тон и рабочие темы отсекаем,
        если в самом сообщении их нет. При fill=True пустые места добиваем пробой той же интонации
        (тот же тип реплики и тот же круг), чтобы модель всегда видела живую манеру, а не только описание.
        """
        self._load()
        q = _norm(query)[-self.max_context :]
        if not q or not self._items:
            return []
        qt = set(_tokens(q))
        qc = {w for w in qt if w not in _STOP and len(w) > 2}
        qg = set(_trigrams(q))
        qtag = intent_tag(q)
        who = _norm(contact).lower()
        who_first = who.split(" ")[0] if who else ""
        banned = {_norm(r).lower() for r in (exclude_replies or set())}
        work_q = bool(_WORK_RE.search(q))
        formal_q = bool(_FORMAL_RE.search(q)) or work_q
        scored: list[tuple[float, _Ex]] = []
        for ex in self._items:
            if banned and _norm(ex.reply).lower() in banned:
                continue
            if avoid_mat and ex.mat:
                continue
            if ex.work and not work_q:
                continue
            jac = len(qt & ex.tokens) / len(qt | ex.tokens) if (qt or ex.tokens) else 0.0
            tri = len(qg & ex.grams) / len(qg | ex.grams) if (qg or ex.grams) else 0.0
            s = 0.6 * jac + 0.4 * tri
            if qtag != "statement" and ex.tag == qtag:
                s += 0.12
            if qc and (qc & ex.content):
                s += 0.06
            if who and (ex.contact == who or (who_first and ex.contact == who_first)):
                s += 0.10
            if gender in {"female", "male"} and ex.cgender:
                s += 0.08 if ex.cgender == gender else -0.05
            if ex.formal and not formal_q:
                s -= 0.25
            if s >= floor:
                scored.append((s, ex))
        scored.sort(key=lambda p: p[0], reverse=True)
        out: list[tuple[str, str]] = []
        seen: set[str] = set()
        for _s, ex in scored:
            key = _norm(ex.reply).lower()[:40]
            if key in seen:
                continue
            seen.add(key)
            out.append((ex.context, _bubbled(ex.reply)))
            if len(out) >= k:
                break
        if fill and len(out) < k:
            import zlib

            pool = [
                ex for ex in self._items
                if not ex.formal and not ex.work
                and len(_norm(ex.reply)) <= 70
                and (not avoid_mat or not ex.mat)
                and (not banned or _norm(ex.reply).lower() not in banned)
                and (ex.cgender == gender if gender in {"female", "male"} and ex.cgender else True)
                and (qtag == "statement" or ex.tag == qtag)
            ]
            pool.sort(key=lambda e: zlib.crc32((q + "|" + e.reply).encode("utf-8")))
            for ex in pool:
                key = _norm(ex.reply).lower()[:40]
                if key in seen:
                    continue
                seen.add(key)
                out.append((ex.context, _bubbled(ex.reply)))
                if len(out) >= k:
                    break
        return out

    def block(
        self,
        query: str,
        *,
        contact: str = "",
        register: str = "",
        k: int = 5,
        exclude_replies: set[str] | None = None,
        gender: str = "",
    ) -> str:
        hits = self.search(
            query,
            contact=contact,
            k=k,
            avoid_mat=(register == "family"),
            exclude_replies=exclude_replies,
            gender=gender,
            fill=True,
        )
        if not hits:
            return ""
        lines = [
            "как ты реально отвечал в похожих ситуациях (только длина, тон, словечки; не содержание, не факты, не имена; "
            "« / » между фразами = отдельные сообщения подряд, так ты и пишешь):"
        ]
        for ctx, rep in hits:
            bubbles = [b.strip() for b in rep.splitlines() if b.strip()]
            lines.append(f"- «{ctx[-110:]}» → {' / '.join(bubbles)[:160]}")
        return "\n".join(lines)
