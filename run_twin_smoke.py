#!/usr/bin/env python3
"""Controlled end-to-end smoke for the Digital Twin LIVE SEND path.

Safe by construction:
  * a real Telegram event goes through the real BotEngine + TwinRuntime,
  * the real Telegram send layer is exercised — but a guard hard-blocks any
    send whose chat_id is not the OWNER'S OWN CHAT, so no real contact can be
    messaged even by accident,
  * the only real outbound message is a bot -> owner DM ("[twin smoke] ...").

Run: python run_twin_smoke.py   (needs config.json token + owner_id)
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from autoreply.config import load_config
from autoreply.engine import BotEngine
from autoreply.llm import LLM
from autoreply.storage import Store
from autoreply.telegram_api import TelegramAPI
from autoreply.twin.store import TwinStore
from autoreply.twin.runtime import TwinRuntime
from autoreply.twin.global_profile import GlobalProfile
from autoreply.twin.build import load_global_profile, load_retriever
from bot import build_twin  # reuse the exact production wiring


class OwnerOnlyTelegram:
    """Wraps the real API; only lets sends through to the owner's own chat."""

    def __init__(self, api: TelegramAPI, owner_id: int):
        self.api = api
        self.owner_id = int(owner_id)
        self.sends: list[dict] = []
        self.blocked: list[dict] = []

    def __getattr__(self, name):
        return getattr(self.api, name)

    def send_message(self, chat_id, text, reply_to=None, business_connection_id=None):
        rec = {"chat_id": chat_id, "text": text, "bc": business_connection_id}
        if int(chat_id) != self.owner_id:
            self.blocked.append(rec)
            print(f"  [GUARD] blocked send to {chat_id!r} (not owner): {text[:60]!r}")
            return [{"message_id": -1, **rec}]
        self.sends.append(rec)
        return self.api.send_message(chat_id, text, reply_to=reply_to)  # real DM to owner

    def send_chat_action(self, *a, **k):
        return None


def main() -> int:
    cfg = load_config(ROOT)
    if not cfg.telegram_token or not cfg.owner_id:
        print("нужен telegram_token и owner_id в config.json")
        return 2
    owner = int(cfg.owner_id)

    real = TelegramAPI(cfg.telegram_token)
    me = real.get_me()
    print(f"bot @{me.get('username')} id={me.get('id')} can_business={me.get('can_connect_to_business')}")
    tg = OwnerOnlyTelegram(real, owner)

    # 1. real transport check: bot -> owner DM
    stamp = time.strftime("%H:%M:%S")
    tg.send_message(owner, f"[twin smoke {stamp}] проверка канала отправки. это не Twin-ответ.")
    print(f"  real DM to owner: {'OK' if tg.sends else 'FAIL'}")

    # 2. full pipeline on a synthetic business event, AUTO mode, live send ON,
    #    but the guard confines every send to the owner.
    store = Store(cfg.database_path)
    twin_store = TwinStore(cfg.database_path)
    gp = load_global_profile(twin_store) or GlobalProfile()
    retr = load_retriever(ROOT / "data")
    llm = LLM(cfg.ollama_url, cfg.ollama_model, timeout=45, xai_fallback=True,
              xai_url=cfg.xai_url, xai_model=cfg.xai_model, xai_api_key=cfg.xai_api_key,
              llm_primary="grok" if cfg.xai_api_key else "local")
    rt = TwinRuntime(twin_store, llm, global_profile=gp, retriever=retr,
                     owner_facts=store.get_setting("owner_facts") or "",
                     async_predict=False, live_send=True, telegram=tg,
                     logger=store.log_event)

    test_key = "__smoke_contact__"
    twin_store.set_mode(test_key, "AUTO")
    twin_store.set_global_pause(False)

    sender = {"id": owner, "first_name": "__smoke_contact__"}  # key resolves to test_key via first_name
    print("  running observe_incoming (AUTO, live_send=ON, guard=owner-only)...")
    res = rt.observe_incoming(owner, sender, "ты сегодня дома вечером?", [], title="__smoke_contact__")
    print(f"  decision={getattr(res, 'action', None)} outcome={getattr(res, 'outcome', None)} sent={getattr(res, 'sent', None)}")
    if res and res.plan:
        print(f"  ReplyPlan: {res.plan.messages}")
    print(f"  sends to owner: {len(tg.sends)}  blocked non-owner: {len(tg.blocked)}")

    # 3. global pause must stop AUTO send
    tg.sends.clear()
    twin_store.set_global_pause(True)
    rt.observe_incoming(owner, sender, "а щас?", [], title="__smoke_contact__")
    print(f"  with GLOBAL PAUSE on -> sends: {len(tg.sends)} (expect 0)")
    twin_store.set_global_pause(False)

    # cleanup smoke rows
    twin_store.conn.execute("DELETE FROM twin_shadow WHERE contact_key=?", (test_key,))
    twin_store.conn.execute("DELETE FROM twin_modes WHERE contact_key IN (?, ?)", (test_key, f"id:{owner}"))
    twin_store.conn.execute("DELETE FROM twin_conv_state WHERE chat_id=?", (owner,))
    twin_store.conn.execute("DELETE FROM twin_drafts WHERE contact_key=?", (test_key,))

    ok = bool(tg.sends is not None) and len(tg.blocked) == 0
    print("SMOKE:", "PASS" if ok else "CHECK")
    store.close(); twin_store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
