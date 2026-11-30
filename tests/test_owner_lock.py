"""Only the owner's Telegram account may steer the bot or have it act inside their chats."""
from __future__ import annotations

import http.client
import json
import socket
import tempfile
import unittest
from pathlib import Path

from autoreply.status_server import TOKEN_HEADER, StatusServer, load_or_create_token
from autoreply.storage import Store
from tests.fakes import FakeLLM, FakeTelegram, business_connection_update, business_msg, user_msg
from tests.test_business import make_engine

OWNER = 1
STRANGER = 99


class ForeignBusinessConnectionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.llm = FakeLLM("ок")
        self.engine = make_engine(self.store, self.tg, self.llm, owner_id=OWNER)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def _owner_notices(self):
        return [s for s in self.tg.sent if s["chat_id"] == OWNER and "подключил" in str(s.get("text"))]

    def test_foreign_connection_update_is_refused_and_owner_told_once(self):
        for upd_id in (9001, 9002):
            upd = business_connection_update(conn_id="evil-1", user_id=STRANGER)
            upd["update_id"] = upd_id
            r = self.engine.handle_update(upd)
            self.assertEqual(r["action"], "connection_foreign")
        self.assertIsNone(self.store.get_connection("evil-1"))
        self.assertEqual(len(self._owner_notices()), 1)

    def test_owner_connection_still_accepted(self):
        r = self.engine.handle_update(business_connection_update(conn_id="mine-2", user_id=OWNER))
        self.assertEqual(r["action"], "connection_on")
        self.assertIsNotNone(self.store.get_connection("mine-2"))

    def test_message_through_foreign_connection_is_ignored(self):
        self.tg.connections["evil-2"] = {
            "id": "evil-2",
            "user": {"id": STRANGER, "first_name": "Eve"},
            "user_chat_id": STRANGER,
            "is_enabled": True,
            "can_reply": True,
        }
        r = self.engine.handle_update(business_msg("привет", conn_id="evil-2", chat_id=555, user_id=555))
        self.assertEqual(r["action"], "unknown_connection")
        self.assertEqual([s for s in self.tg.sent if s["chat_id"] == 555], [])
        self.assertIsNone(self.store.get_chat(555))
        self.assertIsNone(self.store.get_connection("evil-2"))

    def test_message_through_stored_foreign_connection_is_ignored(self):
        self.store.upsert_connection(
            {"id": "legacy", "user": {"id": STRANGER}, "user_chat_id": STRANGER, "is_enabled": True, "can_reply": True}
        )
        r = self.engine.handle_update(business_msg("привет", conn_id="legacy", chat_id=556, user_id=556))
        self.assertEqual(r["action"], "unknown_connection")
        self.assertEqual([s for s in self.tg.sent if s["chat_id"] == 556], [])

    def test_message_without_connection_id_is_ignored(self):
        r = self.engine.handle_update(business_msg("привет", conn_id="", chat_id=557, user_id=557))
        self.assertEqual(r["action"], "unknown_connection")
        self.assertIsNone(self.store.get_chat(557))

    def test_unknown_connection_is_adopted_only_if_telegram_says_owner(self):
        # fresh database, but Telegram confirms this connection belongs to the owner
        r = self.engine.handle_update(business_msg("привет", conn_id="mine-3", chat_id=558, user_id=558))
        self.assertNotEqual(r["action"], "unknown_connection")
        self.assertEqual(self.store.get_connection("mine-3")["user_id"], OWNER)

    def test_unverifiable_connection_is_ignored(self):
        def boom(_cid):
            raise RuntimeError("telegram down")

        self.tg.get_business_connection = boom
        r = self.engine.handle_update(business_msg("привет", conn_id="who-knows", chat_id=559, user_id=559))
        self.assertEqual(r["action"], "unknown_connection")


class CommandAccessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.tg = FakeTelegram()
        self.engine = make_engine(self.store, self.tg, FakeLLM("ок"), owner_id=OWNER)
        self.tg.admins[-70] = [{"user": {"id": 7, "is_bot": False}}]

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_no_command_works_for_group_members_or_group_admins(self):
        mid = 10
        for uid in (STRANGER, 7):
            for cmd in ("/stats", "/status", "/id", "/help", "/dryrun off", "/auto on", "/mode always", "/clear"):
                mid += 1
                self.engine.handle_update(user_msg(cmd, chat_id=-70, user_id=uid, chat_type="supergroup", message_id=mid))
        self.assertEqual(self.tg.sent, [])
        self.assertNotEqual((self.store.get_chat(-70) or {}).get("mode"), "always")

    def test_stranger_cannot_flip_dry_run_in_private(self):
        before = self.engine.dry_run()
        self.engine.handle_update(user_msg("/dryrun off", chat_id=STRANGER, user_id=STRANGER, message_id=50))
        self.engine.handle_update(user_msg("/dryrun on", chat_id=STRANGER, user_id=STRANGER, message_id=51))
        self.assertEqual(self.engine.dry_run(), before)
        self.assertNotIn("DRY", " ".join(str(s.get("text")) for s in self.tg.sent if s["chat_id"] == STRANGER))

    def test_owner_commands_still_work_in_group(self):
        self.engine.handle_update(user_msg("/id", chat_id=-70, user_id=OWNER, chat_type="supergroup", message_id=60))
        self.assertIn("chat_id", self.tg.sent[-1]["text"])


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class StatusServerLockTests(unittest.TestCase):
    TOKEN = "t" * 40

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "t.db")
        self.engine = make_engine(self.store, FakeTelegram(), FakeLLM("ок"), owner_id=OWNER, dry_run=True)
        self.port = _free_port()
        self.server = StatusServer("127.0.0.1", self.port, self.engine, self.store, token=self.TOKEN)
        self.server.start()

    def tearDown(self):
        self.server.stop()
        self.store.close()
        self.tmp.cleanup()

    def _call(self, method, path, headers=None, body=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest(method, path, skip_host=True)
            conn.putheader("Host", host or f"127.0.0.1:{self.port}")
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            payload = json.dumps(body).encode("utf-8") if body is not None else b""
            if body is not None:
                conn.putheader("Content-Type", "application/json")
                conn.putheader("Content-Length", str(len(payload)))
            conn.endheaders(payload)
            resp = conn.getresponse()
            data = resp.read()
            return resp.status, dict(resp.getheaders()), data
        finally:
            conn.close()

    def test_health_is_open_everything_else_needs_token(self):
        self.assertEqual(self._call("GET", "/health")[0], 200)
        for path in ("/status", "/chats", "/logs", "/drafts"):
            self.assertEqual(self._call("GET", path)[0], 401, path)
            self.assertEqual(self._call("GET", path, {TOKEN_HEADER: "wrong"})[0], 401, path)
            self.assertEqual(self._call("GET", path, {TOKEN_HEADER: self.TOKEN})[0], 200, path)

    def test_control_needs_token_and_changes_nothing_without_it(self):
        self.assertTrue(self.engine.dry_run())
        code, _, _ = self._call("POST", "/control", body={"dry_run": False})
        self.assertEqual(code, 401)
        self.assertTrue(self.engine.dry_run())
        code, _, _ = self._call("POST", "/control", {TOKEN_HEADER: self.TOKEN}, body={"dry_run": False})
        self.assertEqual(code, 200)
        self.assertFalse(self.engine.dry_run())

    def test_web_page_requests_are_refused_even_with_token(self):
        code, headers, _ = self._call("GET", "/status", {TOKEN_HEADER: self.TOKEN, "Origin": "https://evil.example"})
        self.assertEqual(code, 403)
        code, _, _ = self._call("POST", "/control", {TOKEN_HEADER: self.TOKEN, "Origin": "null"}, body={"dry_run": False})
        self.assertEqual(code, 403)
        self.assertTrue(self.engine.dry_run())
        self.assertFalse(any(k.lower().startswith("access-control") for k in headers))

    def test_options_preflight_is_refused_without_cors_headers(self):
        code, headers, _ = self._call("OPTIONS", "/control", {"Origin": "https://evil.example"})
        self.assertEqual(code, 403)
        self.assertFalse(any(k.lower().startswith("access-control") for k in headers))

    def test_dns_rebinding_host_is_refused(self):
        code, _, _ = self._call("GET", "/status", {TOKEN_HEADER: self.TOKEN}, host=f"evil.example:{self.port}")
        self.assertEqual(code, 403)
        code, _, _ = self._call("GET", "/health", host="evil.example")
        self.assertEqual(code, 403)

    def test_localhost_host_header_is_fine(self):
        code, _, _ = self._call("GET", "/status", {TOKEN_HEADER: self.TOKEN}, host=f"localhost:{self.port}")
        self.assertEqual(code, 200)


class StatusTokenTests(unittest.TestCase):
    def test_token_is_created_once_and_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "data" / "status.token"
            first = load_or_create_token(path)
            self.assertGreaterEqual(len(first), 24)
            self.assertEqual(load_or_create_token(path), first)

    def test_server_refuses_to_start_without_a_real_token(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "t.db")
            engine = make_engine(store, FakeTelegram(), FakeLLM("ок"), owner_id=OWNER)
            with self.assertRaises(ValueError):
                StatusServer("127.0.0.1", _free_port(), engine, store, token="short").start()
            store.close()


if __name__ == "__main__":
    unittest.main()
