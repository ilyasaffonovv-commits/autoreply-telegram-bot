from __future__ import annotations

"""KNOWN / INFERRED / UNKNOWN fact separation and the OWNER_REQUIRED gate.

The twin must never invent life facts about Owner ("I'm at the shop", "I'll pay",
"I'll come tomorrow", "I agree"). Every fact the model might need is tagged:

    KNOWN    - explicitly recorded by the owner (owner_facts / /me / /note)
    INFERRED - derived from conversation history, usable but marked low-trust
    UNKNOWN  - not available; if a reply needs it -> OWNER_REQUIRED

`requires_owner` also covers the section-11 hard list (money, deals, promises,
unconfirmed meetings, conflicts, intimate/legal questions, codes, passwords...).
"""

import re
from dataclasses import dataclass, field
from typing import Literal

FactStatus = Literal["KNOWN", "INFERRED", "UNKNOWN"]

# Hard topics that always need the owner, regardless of phrasing confidence.
_OWNER_TOPICS = re.compile(
    r"(?iu)("
    r"\b(деньг|денег|оплат|платить|заплач|перевод|перевести|долг|займ|занять|"
    r"кредит|скинь\s+\d|скинуть\s+денег|карт[аеу]\s|реквизит|invoice|payment|"
    r"paypal|usdt|bitcoin|iban|crypto|крипт)"
    r"|\b(куплю|продам|продать|купить|заказ|сделк|договор|контракт|аренд|"
    r"расписк|обязательств)"
    r"|\b(работ[ауеы]|вакансия|оффер|зарплат|собеседовани|устрой)"
    r"|\b(парол|password|логин|токен|token|seed\s*phrase|мнемоник|cvv|"
    r"код\s+(из\s+)?(смс|sms|подтвержд)|verification\s+code|одноразов\w*\s+код)"
    r"|\b(паспорт|снилс|инн\b|номер\s+карты|дата\s+рождения\s+полн)"
    r"|\b(встрет|встреч|приед|подъед|во\s+сколько\s+(ты\s+)?(будешь|придёшь|приедешь)|"
    r"давай\s+в\s+\d{1,2}([:.]\d{2})?\b)"
    r"|\b(суд|адвокат|юрист|полиц|нотариус|штраф|иск\b)"
    r"|\b(расстан|разойд|изменил|развод|помолвк|предложени\s+руки)"
    r"|\b(нюдс|интим|секс(ом)?\s+займ|скинь\s+фото\s+голо|прислать\s+ню)"
    r")"
)

# Phrases the twin must never emit on its own initiative (unverified commitments).
_FORBIDDEN_SELF_CLAIMS = re.compile(
    r"(?iu)("
    r"я\s+(сейчас|щас)\s+(в|на)\s+\w+"          # "я сейчас в магазине"
    r"|я\s+(завтра|сегодня|скоро|потом)\s+(приед|приду|буду|заеду|подъеду)"
    r"|я\s+заплач|я\s+переведу|я\s+скину\s+денег|я\s+оплачу"
    r"|я\s+согласен|я\s+соглас|договорились|по\s+рукам"
    r"|я\s+обещаю|обещаю\b"
    r"|буду\s+в\s+\d{1,2}([:.]\d{2})?\b"
    r"|через\s+\d{1,3}\s*(минут|час)"
    r")"
)

_AGREE_TRIGGER = re.compile(r"(?iu)(согласен\?|договорил|подтверд|ты\s+за\??$|идёт\?|ок\?)")


def requires_owner(incoming_text: str) -> bool:
    """Section 11 gate: does answering this message need the owner's decision?"""
    t = (incoming_text or "").strip()
    if not t:
        return False
    if _OWNER_TOPICS.search(t):
        return True
    return False


def reply_makes_forbidden_claim(reply_text: str) -> bool:
    """True if a generated reply invents an unverified commitment/fact."""
    return bool(_FORBIDDEN_SELF_CLAIMS.search(reply_text or ""))


def classify_fact(key: str, known_facts_blob: str, history_blob: str = "") -> FactStatus:
    """Classify whether a fact `key` is KNOWN / INFERRED / UNKNOWN."""
    k = (key or "").strip().lower()
    if not k:
        return "UNKNOWN"
    if k in (known_facts_blob or "").lower():
        return "KNOWN"
    if k in (history_blob or "").lower():
        return "INFERRED"
    return "UNKNOWN"


@dataclass
class FactBook:
    """Owner-authored KNOWN facts plus INFERRED facts pulled from history."""

    known: str = ""
    inferred: list[str] = field(default_factory=list)

    def status(self, key: str) -> FactStatus:
        return classify_fact(key, self.known, " ".join(self.inferred))

    def need_owner_for(self, keys: list[str]) -> list[str]:
        """Return the subset of keys that are UNKNOWN (answer needs the owner)."""
        return [k for k in keys if self.status(k) == "UNKNOWN"]

    def prompt_block(self, max_chars: int = 1200) -> str:
        parts = []
        if self.known.strip():
            parts.append("ИЗВЕСТНЫЕ ФАКТЫ (можно опираться):\n" + self.known.strip())
        if self.inferred:
            parts.append(
                "ПРЕДПОЛОЖЕНИЯ из переписки (низкое доверие, не выдавай за факт):\n"
                + "\n".join(f"- {x}" for x in self.inferred[:8])
            )
        parts.append(
            "Чего нет выше — НЕ ВЫДУМЫВАЙ. Если ответ требует неизвестного факта "
            "или твоего решения — это OWNER_REQUIRED."
        )
        return "\n\n".join(parts)[:max_chars]
