from __future__ import annotations

import ipaddress
import json
import socket
import ssl
import time
import urllib.error
import urllib.request
from typing import Any, Callable
from urllib.parse import urlparse


class HttpError(Exception):
    def __init__(self, status: int, body: str, retry_after: float | None = None):
        super().__init__(f"HTTP {status}: {body[:300]}")
        self.status = status
        self.body = body
        self.retry_after = retry_after


def host_is_public(host: str) -> bool:
    host = (host or "").split("%")[0].strip().strip("[]").lower()
    if not host or host in {"localhost", "127.0.0.1", "::1", "0.0.0.0"}:
        return False
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0])
        except ValueError:
            return False
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


class PublicRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlparse(newurl)
        if parsed.scheme not in {"http", "https"} or not host_is_public(parsed.hostname or ""):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_opener() -> urllib.request.OpenerDirector:
    ctx = ssl.create_default_context()
    https = urllib.request.HTTPSHandler(context=ctx)
    return urllib.request.build_opener(https, PublicRedirectHandler)


_OPENER = _build_opener()


def http_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    retries: int = 3,
    sleeper: Callable[[float], None] | None = None,
) -> dict[str, Any] | list[Any] | None:
    sleep = sleeper or time.sleep
    body_bytes = None
    req_headers = {"Accept": "application/json", "User-Agent": "YourAutoReplyBot/1.0"}
    if headers:
        req_headers.update(headers)
    if payload is not None:
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")

    last_exc: Exception | None = None
    for attempt in range(max(1, retries)):
        req = urllib.request.Request(url, data=body_bytes, headers=req_headers, method=method.upper())
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                raw = resp.read()
                if not raw:
                    return None
                return json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            retry_after = None
            ra = exc.headers.get("Retry-After") if exc.headers else None
            if ra:
                try:
                    retry_after = float(ra)
                except ValueError:
                    retry_after = None
            if exc.code == 429 and attempt + 1 < retries:
                sleep(retry_after if retry_after is not None else 1.0 * (attempt + 1))
                last_exc = HttpError(exc.code, raw, retry_after)
                continue
            if exc.code >= 500 and attempt + 1 < retries:
                sleep(0.4 * (2 ** attempt))
                last_exc = HttpError(exc.code, raw, retry_after)
                continue
            raise HttpError(exc.code, raw, retry_after) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            last_exc = exc
            if attempt + 1 < retries:
                sleep(0.4 * (2 ** attempt))
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("http_json exhausted retries")


def http_bytes(
    url: str,
    timeout: float = 30.0,
    retries: int = 3,
    sleeper: Callable[[float], None] | None = None,
    headers: dict[str, str] | None = None,
) -> bytes:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not host_is_public(parsed.hostname or ""):
        raise HttpError(400, "blocked url")
    sleep = sleeper or time.sleep
    req_headers = {"User-Agent": "YourAutoReplyBot/1.1 (personal; +https://t.me) Mozilla/5.0"}
    if headers:
        req_headers.update(headers)
    last_exc: Exception | None = None
    for attempt in range(max(1, retries)):
        req = urllib.request.Request(url, headers=req_headers, method="GET")
        try:
            with _OPENER.open(req, timeout=timeout) as resp:
                return (resp.read(400_000) or b"")[:400_000]
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            if exc.code >= 500 and attempt + 1 < retries:
                sleep(0.4 * (2 ** attempt))
                last_exc = HttpError(exc.code, raw)
                continue
            raise HttpError(exc.code, raw) from exc
        except (urllib.error.URLError, TimeoutError, socket.timeout, ConnectionError) as exc:
            last_exc = exc
            if attempt + 1 < retries:
                sleep(0.4 * (2 ** attempt))
                continue
            raise
    if last_exc:
        raise last_exc
    raise RuntimeError("http_bytes exhausted retries")


def http_multipart(
    url: str,
    fields: dict[str, str],
    files: list[tuple[str, str, str, bytes]],
    timeout: float = 60.0,
    headers: dict[str, str] | None = None,
) -> dict[str, Any] | list[Any] | None:
    boundary = "----FormBoundary7MA4YWxkTrZu0gW"
    chunks: list[bytes] = []
    for key, value in fields.items():
        chunks.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n"
            ).encode("utf-8")
        )
    for field, filename, ctype, data in files:
        header = (
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode("utf-8")
        chunks.append(header + data + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    body = b"".join(chunks)
    req_headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "User-Agent": "YourAutoReplyBot/1.0",
    }
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(
        url,
        data=body,
        headers=req_headers,
        method="POST",
    )
    try:
        with _OPENER.open(req, timeout=timeout) as resp:
            raw = resp.read()
            if not raw:
                return None
            return json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        raise HttpError(exc.code, raw) from exc


def host_port_from_url(url: str) -> tuple[str, int]:
    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    return host, int(port)
