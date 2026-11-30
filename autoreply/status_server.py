from __future__ import annotations

import hmac
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .secrets import redact

TOKEN_HEADER = "X-Status-Token"


def load_or_create_token(path: Path) -> str:
    """The local control API's key lives in a file next to the data; created on first start, never printed."""
    try:
        token = path.read_text(encoding="utf-8").strip()
    except OSError:
        token = ""
    if len(token) < 24:
        token = secrets.token_urlsafe(32)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token + "\n", encoding="utf-8")
    return token


class StatusServer:
    """Local status/control API for the owner's own scripts.

    Locked down on purpose: a web page open in the owner's browser can reach 127.0.0.1 too, so
    (1) every call except /health needs the token, (2) a request that carries an Origin header
    (= sent by a web page) is refused and there are no CORS headers, (3) the Host header must be
    the loopback address (blocks DNS rebinding)."""

    def __init__(self, host: str, port: int, engine: Any, store: Any, token: str = ""):
        self.host = host
        self.port = int(port)
        self.engine = engine
        self.store = store
        self.token = token
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if len(self.token) < 24:
            raise ValueError("status token is missing or too short")
        engine = self.engine
        store = self.store
        token = self.token
        allowed_hosts = {f"127.0.0.1:{self.port}", f"localhost:{self.port}", f"[::1]:{self.port}"}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def _send(self, code: int, payload: Any) -> None:
                raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                try:
                    self.send_response(code)
                    self.send_header("Content-Type", "application/json; charset=utf-8")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except (BrokenPipeError, ConnectionResetError):
                    return

            def _allowed(self, path: str) -> bool:
                if self.headers.get("Origin") is not None or (self.headers.get("Host") or "").lower() not in allowed_hosts:
                    self._send(403, {"ok": False, "error": "forbidden"})
                    return False
                if path in ("/health", "/"):
                    return True
                given = self.headers.get(TOKEN_HEADER) or ""
                if not hmac.compare_digest(given.encode("utf-8"), token.encode("utf-8")):
                    self._send(401, {"ok": False, "error": "token required"})
                    return False
                return True

            def do_OPTIONS(self) -> None:  # noqa: N802
                self._send(403, {"ok": False, "error": "forbidden"})  # no CORS: web pages must not talk to this API

            def do_GET(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if not self._allowed(path):
                    return
                if path in ("/health", "/"):
                    self._send(200, {"ok": True})
                    return
                if path == "/status":
                    self._send(200, engine.snapshot())
                    return
                if path == "/chats":
                    self._send(200, {"chats": store.list_chats(80)})
                    return
                if path == "/logs":
                    events = []
                    for ev in store.recent_events(100):
                        msg = redact(str(ev.get("message") or ""))[:400]
                        events.append({**ev, "message": msg[:400]})
                    self._send(200, {"events": events})
                    return
                if path == "/drafts":
                    self._send(200, {"drafts": store.recent_drafts(20)})
                    return
                self._send(404, {"ok": False, "error": "not found"})

            def do_POST(self) -> None:  # noqa: N802
                path = urlparse(self.path).path
                if not self._allowed(path):
                    return
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(min(length, 1_000_000)) if length else b"{}"
                try:
                    data = json.loads(raw.decode("utf-8") or "{}")
                except json.JSONDecodeError:
                    self._send(400, {"ok": False, "error": "invalid json"})
                    return
                if path == "/test-llm":
                    prompt = str((data or {}).get("prompt") or "").strip()
                    if not prompt:
                        self._send(400, {"ok": False, "error": "prompt required"})
                        return
                    try:
                        result = engine.llm.generate(
                            [{"role": "user", "content": prompt}],
                            engine.cfg.system_prompt,
                        )
                        self._send(
                            200,
                            {
                                "ok": True,
                                "text": result.text,
                                "provider": result.provider,
                                "model": result.model,
                                "fallback": result.used_fallback,
                            },
                        )
                    except Exception as exc:
                        self._send(503, {"ok": False, "error": str(exc)})
                    return
                if path == "/control":
                    if "dry_run" in (data or {}):
                        engine.set_dry_run(bool(data.get("dry_run")))
                    if "global_auto" in (data or {}):
                        engine.set_global_auto(bool(data.get("global_auto")))
                    resume_chat = (data or {}).get("resume_chat")
                    pause_chat = (data or {}).get("pause_chat")
                    try:
                        if resume_chat is not None:
                            engine.resume_chat(int(resume_chat))
                        if pause_chat is not None:
                            engine.pause_chat(int(pause_chat))
                    except (TypeError, ValueError):
                        self._send(400, {"ok": False, "error": "bad chat id"})
                        return
                    self._send(
                        200,
                        {"ok": True, "dry_run": engine.dry_run(), "global_auto": engine.global_auto()},
                    )
                    return
                self._send(404, {"ok": False, "error": "not found"})

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._httpd:
            self._httpd.shutdown()
            self._httpd.server_close()
