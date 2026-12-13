from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

from fastapi import HTTPException, Request

from .config import settings
from .database import db

COOKIE_NAME = "chamcong_session"
SESSION_SECONDS = 12 * 60 * 60
LOGIN_MAX_FAILURES = 5
LOGIN_FAILURE_WINDOW_SECONDS = 60

_login_failures: dict[str, list[float]] = {}
_login_lock = threading.Lock()


def _secret() -> bytes:
    settings.secret_path.parent.mkdir(parents=True, exist_ok=True)
    if not settings.secret_path.exists():
        settings.secret_path.write_bytes(secrets.token_bytes(32))
    try:
        os.chmod(settings.secret_path, 0o600)
    except OSError:
        pass
    return settings.secret_path.read_bytes()


def login_allowed(username: str) -> bool:
    now = time.monotonic()
    with _login_lock:
        attempts = [
            stamp for stamp in _login_failures.get(username, ())
            if now - stamp < LOGIN_FAILURE_WINDOW_SECONDS
        ]
        if attempts:
            _login_failures[username] = attempts
        else:
            _login_failures.pop(username, None)
        return len(attempts) < LOGIN_MAX_FAILURES


def record_login_failure(username: str) -> None:
    now = time.monotonic()
    with _login_lock:
        attempts = [
            stamp for stamp in _login_failures.get(username, ())
            if now - stamp < LOGIN_FAILURE_WINDOW_SECONDS
        ]
        attempts.append(now)
        _login_failures[username] = attempts
        if len(_login_failures) > 1000:
            for key in list(_login_failures)[:200]:
                _login_failures.pop(key, None)


def clear_login_failures(username: str) -> None:
    with _login_lock:
        _login_failures.pop(username, None)


def create_token(username: str) -> str:
    payload = json.dumps(
        {"sub": username, "exp": int(time.time()) + SESSION_SECONDS},
        separators=(",", ":"),
    ).encode()
    encoded = base64.urlsafe_b64encode(payload).rstrip(b"=")
    signature = hmac.new(_secret(), encoded, hashlib.sha256).digest()
    return f"{encoded.decode()}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode()}"


def decode_token(token: str) -> str | None:
    try:
        body, signature = token.split(".", 1)
        expected = hmac.new(_secret(), body.encode(), hashlib.sha256).digest()
        actual = base64.urlsafe_b64decode(signature + "=" * (-len(signature) % 4))
        if not hmac.compare_digest(expected, actual):
            return None
        raw = base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
        payload = json.loads(raw)
        if int(payload["exp"]) < int(time.time()):
            return None
        return str(payload["sub"])
    except (ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def current_user(request: Request) -> str:
    if settings.auth_disabled:
        username = (
            request.headers.get("x-remote-user-name", "").strip()
            or request.headers.get("x-remote-user-id", "").strip()
        )
        if not username:
            raise HTTPException(
                status_code=401,
                detail="Yêu cầu phải đi qua Home Assistant Ingress",
            )
        return username[:160]
    token = request.cookies.get(COOKIE_NAME, "")
    username = decode_token(token)
    if not username:
        raise HTTPException(status_code=401, detail="Phiên đăng nhập đã hết hạn")
    return username


def has_admin() -> bool:
    with db() as conn:
        return conn.execute("SELECT 1 FROM admins LIMIT 1").fetchone() is not None
