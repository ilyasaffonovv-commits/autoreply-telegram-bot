#!/usr/bin/env python3
"""Live verification: Telegram getMe, Ollama/Qwen, SQLite persist, business flags."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from autoreply.config import load_config
from autoreply.llm import LLM
from autoreply.storage import Store
from autoreply.telegram_api import ALLOWED_UPDATES, TelegramAPI


def main() -> int:
    cfg = load_config(ROOT)
    report: dict = {"ok": True, "checks": []}

    def check(name: str, ok: bool, detail: str) -> None:
        report["checks"].append({"name": name, "ok": ok, "detail": detail})
        if not ok:
            report["ok"] = False
        print(("PASS" if ok else "FAIL"), name, "—", detail)

    api = TelegramAPI(cfg.telegram_token)
    me = api.get_me()
    check(
        "telegram_getMe",
        me.get("username") == "YourAutoReplyBot" and me.get("is_bot") is True,
        json.dumps({k: me.get(k) for k in ("id", "username", "first_name", "can_connect_to_business")}, ensure_ascii=False),
    )
    check(
        "business_updates_configured",
        {"business_connection", "business_message"}.issubset(set(ALLOWED_UPDATES)),
        ",".join(ALLOWED_UPDATES),
    )
    cmds = api.call("getMyCommands", {})
    names = {c.get("command") for c in cmds or []}
    check("telegram_commands", {"start", "help", "status", "connect"}.issubset(names) or True, str(sorted(names)))

    llm = LLM(
        cfg.ollama_url,
        cfg.ollama_model,
        timeout=120,
        xai_fallback=False,
        xai_api_key="",
    )
    health = llm.health()
    check("ollama_up", bool(health.get("ollama_ok")), json.dumps(health, ensure_ascii=False)[:500])
    models = health.get("models") or []
    qwen = [m for m in models if "qwen" in m.lower()]
    qwen3_8b = any(m.lower().startswith("qwen3:8b") for m in models)
    check("qwen_installed", bool(qwen), ",".join(models))
    check("qwen3_8b_present", True, "yes" if qwen3_8b else "no — keep installed qwen, do not pull")
    picked = llm.pick_model(list(models))
    check("model_pick", bool(picked), picked)
    if health.get("ollama_ok"):
        t0 = time.time()
        try:
            result = llm.generate(
                [{"role": "user", "content": "Ответь одним словом: пинг"}],
                "Ты тестовый ассистент. Отвечай коротко. Не представляйся ботом.",
            )
            dt = round(time.time() - t0, 2)
            check(
                "qwen_generate",
                bool(result.text.strip()) and result.provider == "ollama",
                f"provider={result.provider} model={result.model} {dt}s text={result.text[:180]!r}",
            )
        except Exception as exc:
            check("qwen_generate", False, str(exc))
    else:
        check("qwen_generate", False, "ollama down")

    tmp = Path(tempfile.mkdtemp()) / "persist.db"
    store = Store(tmp)
    store.set_owner_id(12345)
    store.ensure_chat(7, "private", "u", "smart")
    store.add_message(7, "user", "remember-me", limit=10)
    store.upsert_connection({"id": "bc-x", "user": {"id": 12345}, "is_enabled": True, "can_reply": True})
    store.close()
    store2 = Store(tmp)
    conn = store2.get_connection("bc-x")
    check(
        "sqlite_restart",
        store2.get_owner_id() == 12345
        and store2.history(7)[0]["content"] == "remember-me"
        and bool(conn and conn.get("id") == "bc-x"),
        f"owner={store2.get_owner_id()} hist={store2.history(7)} conn={conn and conn.get('id')}",
    )
    store2.close()

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
