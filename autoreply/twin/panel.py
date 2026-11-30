from __future__ import annotations

"""CONTROL PANEL renderers for the Digital Twin.

Text renderers for the private control bot (`/twin ...`). One system:
`/status` and `/twin status` read the same TwinStore + provider health.

Sections: STATUS · PAUSE · CONTACTS · MODES · SHADOW · DRAFTS · QUALITY · REBUILD.
"""

import json
from typing import Any

from .store import TwinStore
from .modes import MODES


def _mode_counts(twin: TwinStore) -> dict[str, int]:
    out = {m: 0 for m in MODES}
    for row in twin.list_modes():
        mm = str(row.get("mode") or "OFF").upper()
        out[mm] = out.get(mm, 0) + 1
    return out


def status_view(twin: TwinStore, extra: dict[str, Any] | None = None) -> str:
    extra = extra or {}
    agg = twin.evaluation_summary()
    q = f"{agg['OWNER_SIMILARITY_SCORE']:.2f} (n={agg['n']})" if agg else "нет данных"
    mc = _mode_counts(twin)
    non_off = sum(v for k, v in mc.items() if k != "OFF")
    lines = [
        "DIGITAL TWIN",
        f"провайдер: {extra.get('provider', '—')}",
        f"LIVE SEND: {'ON' if extra.get('live_send') else 'OFF (реальные сообщения не уходят)'}",
        f"GLOBAL PAUSE: {'ON — авто-отправка запрещена' if twin.global_pause() else 'OFF'}",
        f"профилей контактов: {len(twin.list_profiles())}",
        f"контактов активны (не OFF): {non_off} "
        f"[SHADOW {mc['SHADOW']} · DRAFT {mc['DRAFT']} · SMART {mc['SMART']} · AUTO {mc['AUTO']}]",
        f"shadow-сэмплов (resolved): {len(twin.shadow_rows(500, resolved_only=True))}",
        f"открытых предсказаний: {len(twin.shadow_rows(500, resolved_only=False)) - len(twin.shadow_rows(500, resolved_only=True))}",
        f"OWNER_SIMILARITY_SCORE: {q}",
    ]
    if extra.get("global_profile_samples"):
        lines.append(f"global profile: {extra['global_profile_samples']} сообщений, retrieval {extra.get('retriever_size', 0)}")
    return "\n".join(lines)


def global_pause_view(twin: TwinStore, arg: str | None = None) -> str:
    a = (arg or "").strip().lower()
    if a in {"on", "1", "yes"}:
        twin.set_global_pause(True)
        return "GLOBAL PAUSE: ON. Ни одного авто-сообщения от аккаунта не уйдёт. SHADOW/DRAFT продолжают учиться."
    if a in {"off", "0", "no"}:
        twin.set_global_pause(False)
        return "GLOBAL PAUSE: OFF."
    return f"GLOBAL PAUSE сейчас {'ON' if twin.global_pause() else 'OFF'}. /twin pause on|off"


def contacts_view(twin: TwinStore, limit: int = 30) -> str:
    profs = twin.list_profiles()[:limit]
    if not profs:
        return "Профилей контактов ещё нет. /twin rebuild после экспорта Telegram."
    modes = {m["contact_key"]: m["mode"] for m in twin.list_modes()}
    lines = []
    for p in profs:
        key = f"id:{p.tg_id}" if p.tg_id else p.contact_key
        mode = modes.get(key) or modes.get(p.contact_key) or "OFF"
        lines.append(
            f"{p.title or p.contact_key}  [{mode}]  {p.relationship}/{p.tone} · "
            f"len~{int(p.avg_msg_len)} · мат {p.profanity:.0%} · reply {p.reply_rate:.0%} · n{p.sample_count}"
        )
    return "\n".join(lines)


def modes_view(twin: TwinStore, args: str | None = None) -> str:
    parts = (args or "").split()
    if len(parts) >= 2 and parts[-1].upper() in MODES:
        key = " ".join(parts[:-1])
        m = twin.set_mode(key, parts[-1].upper())
        return f"{key}: MODE {m}"
    return (
        "MODES: OFF | SHADOW | DRAFT | SMART | AUTO (default OFF)\n"
        "  OFF   — Twin не участвует\n"
        "  SHADOW— предсказывает, сравнивает с твоим ответом, НЕ шлёт\n"
        "  DRAFT — предлагает тебе черновик, НЕ шлёт\n"
        "  SMART — сам решает REPLY/WAIT/IGNORE, НЕ шлёт молча\n"
        "  AUTO  — может отправить (только если LIVE SEND ON и нет паузы)\n"
        "смена: /twin mode <contact_key> <MODE>\n\n" + contacts_view(twin)
    )


def shadow_view(twin: TwinStore, limit: int = 6) -> str:
    rows = twin.shadow_rows(limit, resolved_only=True)
    if not rows:
        return "SHADOW-сравнений ещё нет. Поставь контакту режим SHADOW и подожди свой ответ."
    out = []
    for r in rows:
        try:
            scores = json.loads(r.get("scores") or "{}")
        except (ValueError, TypeError):
            scores = {}
        sim = scores.get("OWNER_SIMILARITY_SCORE")
        head = f"#{r['id']} {r.get('contact_key') or '—'} · {r.get('verdict') or '?'}"
        if sim is not None:
            head += f" · sim {sim:.2f}"
        block = [head, f"  вход: {(r.get('incoming') or '')[:80]}"]
        if r.get("intent"):
            block.append(f"  смысл: {r['intent'][:80]}")
        block.append(f"  твин: {(r.get('prediction') or '').replace(chr(10), ' | ')[:90]}")
        block.append(f"  владелец: {(r.get('real_reply') or '').replace(chr(10), ' | ')[:90]}")
        out.append("\n".join(block))
    return "\n\n".join(out)


def drafts_view(twin: TwinStore, limit: int = 8) -> str:
    rows = twin.recent_twin_drafts(limit)
    if not rows:
        return "Черновиков Twin нет (нужен режим DRAFT или SMART у контакта)."
    out = []
    for r in rows:
        out.append(
            f"#{r['id']} {r.get('contact_key') or '—'} [{r.get('mode')}]\n"
            f"  вход: {(r.get('incoming') or '')[:80]}\n"
            f"  {(r.get('plan_json') or '').replace(chr(10), ' ')[:200]}"
        )
    return "\n\n".join(out)


def quality_view(twin: TwinStore) -> str:
    agg = twin.evaluation_summary()
    if not agg:
        return (
            "QUALITY: недостаточно данных. Нужны resolved shadow-сэмплы "
            "(предсказание твина + твой реальный ответ)."
        )
    return (
        f"QUALITY по {agg['n']} реальным shadow-сэмплам:\n"
        f"  STYLE_MATCH        {agg.get('style', 0):.2f}\n"
        f"  LENGTH_MATCH       {agg.get('length', 0):.2f}\n"
        f"  VOCABULARY_MATCH   {agg.get('vocab', 0):.2f}\n"
        f"  MESSAGE_COUNT      {agg.get('count', 0):.2f}\n"
        f"  TONE_MATCH         {agg.get('tone', 0):.2f}\n"
        f"  DECISION_MATCH     {agg.get('decision', 0):.2f}\n"
        f"  OWNER_SIMILARITY   {agg['OWNER_SIMILARITY_SCORE']:.2f}"
    )


def render(twin: TwinStore, command: str, args: str = "", *, extra: dict[str, Any] | None = None) -> str:
    c = (command or "").strip().lower()
    if c in {"", "status"}:
        return status_view(twin, extra)
    if c == "pause":
        return global_pause_view(twin, args)
    if c == "contacts":
        return contacts_view(twin)
    if c in {"modes", "mode"}:
        return modes_view(twin, args)
    if c == "shadow":
        return shadow_view(twin)
    if c == "drafts":
        return drafts_view(twin)
    if c == "quality":
        return quality_view(twin)
    return "разделы: status | pause on|off | contacts | modes | mode <key> <MODE> | shadow | drafts | quality | rebuild"
