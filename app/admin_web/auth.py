# -*- coding: utf-8 -*-
"""Signed-cookie admin sessions. Passwords stay SHA-256 to match `admins`,
then upgrade to PBKDF2 on a successful login.

The cookie's key is not the bot's token (audit 2026-12-18: whoever had the
token could forge an admin cookie): constants.py `adminSessionSecret`, else a
random key made once and kept in bot_runtime_kv. A session carries its admin's
session version: logout raises it, so every cookie of that admin ends, stolen
ones too. A session lives a day from its last use (sliding).
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from typing import Any, Optional, Tuple

import config

COOKIE_NAME = "yc_admin"
SESSION_TTL_SEC = 24 * 3600
MAX_LOGIN_ATTEMPTS = 8
LOGIN_WINDOW_SEC = 15 * 60
PBKDF2_PREFIX = "pbkdf2_sha256$"
PBKDF2_ROUNDS = 260000
SECRET_KEY = "admin_session_secret"
VERSION_KEY = "admin_session_v_%d"

_login_attempts: dict[str, list[float]] = {}
_attempts_lock = threading.Lock()
_stored_secret: dict[str, bytes] = {}


def _secret() -> bytes:
    extra = getattr(config, "admin_session_secret", None)
    if extra:
        return hashlib.sha256(str(extra).encode("utf-8")).digest()
    database = config.db_path
    if database not in _stored_secret:
        from db import runtime_kv
        stored = runtime_kv.setdefault_kv(SECRET_KEY, secrets.token_hex(32), database=database)
        _stored_secret[database] = hashlib.sha256(stored.encode("utf-8")).digest()
    return _stored_secret[database]


def session_version(admin_id: int) -> int:
    from db import runtime_kv
    try:
        return int(runtime_kv.get_kv(VERSION_KEY % int(admin_id), 0) or 0)
    except (TypeError, ValueError):
        return 0


def revoke_sessions(admin_id: int) -> None:
    """Every cookie of this admin ends (logout): the version they carry is no longer current."""
    from db import runtime_kv
    runtime_kv.incr_kv(VERSION_KEY % int(admin_id))


def sign_session(admin_id: int, mail: str, now: Optional[float] = None) -> str:
    payload = {
        "id": int(admin_id),
        "mail": mail,
        "exp": int((now or time.time()) + SESSION_TTL_SEC),
        "v": session_version(admin_id),
    }
    raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    body = raw.encode("utf-8")
    sig = hmac.new(_secret(), body, hashlib.sha256).hexdigest()
    return body.hex() + "." + sig


def read_session(token: Optional[str], now: Optional[float] = None) -> Optional[dict[str, Any]]:
    if not token or "." not in token:
        return None
    hex_body, sig = token.split(".", 1)
    try:
        body = bytes.fromhex(hex_body)
    except ValueError:
        return None
    expected = hmac.new(_secret(), body, hashlib.sha256).hexdigest()
    # bytes: compare_digest refuses a str with non-ASCII (a 500 for a crafted cookie)
    if not hmac.compare_digest(expected.encode("ascii"), sig.encode("utf-8", "replace")):
        return None
    try:
        payload = json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    if int(payload.get("exp") or 0) < int(now or time.time()):
        return None
    if "id" not in payload or "mail" not in payload:
        return None
    try:
        if int(payload.get("v", -1)) != session_version(int(payload["id"])):
            return None  # logged out since (revoke_sessions), or a cookie from before versions
    except (TypeError, ValueError):
        return None
    return payload


def needs_refresh(payload: dict, now: Optional[float] = None) -> bool:
    """Past half its life: a new cookie with the full day (a session in use does not end)."""
    return int(payload.get("exp") or 0) - int(now or time.time()) < SESSION_TTL_SEC // 2


def hash_password(password: str) -> str:
    """Legacy SHA-256 hex stored by the old PHP admin."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def make_password(password: str) -> str:
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), PBKDF2_ROUNDS)
    return "%s%d$%s$%s" % (PBKDF2_PREFIX, PBKDF2_ROUNDS, salt, dk.hex())


def verify_password(
        password: str, stored: str) -> Tuple[bool, Optional[str]]:
    stored = stored or ""
    if stored.startswith(PBKDF2_PREFIX):
        try:
            rest = stored[len(PBKDF2_PREFIX):]
            rounds_s, salt, hexdk = rest.split("$", 2)
            rounds = int(rounds_s)
        except ValueError:
            burn_password_time(password)
            return False, None
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("ascii"), rounds)
        if not hmac.compare_digest(dk.hex().encode(), hexdk.encode("utf-8", "replace")):
            return False, None
        if rounds != PBKDF2_ROUNDS:
            return True, make_password(password)
        return True, None
    legacy = hash_password(password)
    if len(stored) != len(legacy) or not hmac.compare_digest(legacy.encode(), stored.encode("utf-8", "replace")):
        burn_password_time(password)
        return False, None
    return True, make_password(password)


def burn_password_time(password: str) -> None:
    """A login for a mail no admin has takes as long as one with a wrong password: the time of
    the answer does not tell which mails are admins'."""
    hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), b"no-such-admin", PBKDF2_ROUNDS)


def login_allowed(key: str, now: Optional[float] = None, limit: int = MAX_LOGIN_ATTEMPTS) -> bool:
    """Fewer than `limit` failures under `key` (an address, an account) in the window.
    The threads of the admin's pool share the counts: a lock, and keys with none left go."""
    when = now or time.time()
    with _attempts_lock:
        stamps = [t for t in _login_attempts.get(key, []) if when - t < LOGIN_WINDOW_SEC]
        if stamps:
            _login_attempts[key] = stamps
        else:
            _login_attempts.pop(key, None)
        return len(stamps) < limit


def register_login_failure(key: str, now: Optional[float] = None) -> None:
    when = now or time.time()
    with _attempts_lock:
        _login_attempts.setdefault(key, []).append(when)


def clear_login_failures(key: str) -> None:
    with _attempts_lock:
        _login_attempts.pop(key, None)
