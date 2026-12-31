"""Single-owner sign-in for the personal university.

How it works:

* Only the address in ``UNIVERSITY_EMAIL`` (plus any spellings listed in
  ``UNIVERSITY_EMAIL_ALIASES``) can sign in. Nothing about the owner lives in
  the code; it all comes from environment variables.
* There is no default password. The owner asks for a 6 digit code, which is
  emailed through Resend, and uses it to set a password. The same flow resets
  a forgotten password.
* Codes are stored only as hashes, expire after 15 minutes and allow 5 tries.
  Code requests are limited to 1 a minute and 6 an hour.
* Passwords are hashed with scrypt. Five wrong passwords lock sign-in for
  15 minutes.
* A session is an HttpOnly cookie signed with HMAC-SHA256. Setting a new
  password signs out every other session.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from backend.university.storage import get_store

CODE_TTL = 15 * 60
CODE_TRIES = 5
CODE_GAP = 60
CODES_PER_HOUR = 6
LOGIN_TRIES = 5
LOCK_SECONDS = 15 * 60
SESSION_DAYS = 30
MIN_PASSWORD = 12
COOKIE = "apu_session"

_SCRYPT = {"n": 2**15, "r": 8, "p": 1}


class AuthError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# ---------------------------------------------------------------- settings


def _norm(email: str) -> str:
    return (email or "").strip().lower()


def owner_email() -> str:
    return _norm(os.environ.get("UNIVERSITY_EMAIL", ""))


def allowed_emails() -> set[str]:
    owner = owner_email()
    if not owner:
        return set()
    extra = [_norm(x) for x in os.environ.get("UNIVERSITY_EMAIL_ALIASES", "").split(",")]
    return {owner, *[x for x in extra if x]}


def code_recipient() -> str:
    return _norm(os.environ.get("UNIVERSITY_CODE_TO", "")) or owner_email()


def configured() -> bool:
    return bool(owner_email())


def mask(email: str) -> str:
    name, _, domain = email.partition("@")
    if not domain:
        return "your inbox"
    shown = name[:2] + "*" * max(1, len(name) - 3) + name[-1:] if len(name) > 3 else name[:1] + "**"
    return f"{shown}@{domain}"


def is_allowed(email: str) -> bool:
    return _norm(email) in allowed_emails()


# ---------------------------------------------------------------- hashing


def hash_password(password: str, salt: bytes | None = None) -> dict[str, Any]:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, dklen=32, maxmem=64 * 1024 * 1024, **_SCRYPT)
    return {"algo": "scrypt", **_SCRYPT, "salt": salt.hex(), "hash": digest.hex()}


def check_password(password: str, record: dict[str, Any]) -> bool:
    try:
        digest = hashlib.scrypt(
            password.encode("utf-8"),
            salt=bytes.fromhex(record["salt"]),
            n=int(record["n"]),
            r=int(record["r"]),
            p=int(record["p"]),
            dklen=32,
            maxmem=64 * 1024 * 1024,
        )
    except (KeyError, ValueError):
        return False
    return hmac.compare_digest(digest.hex(), record.get("hash", ""))


def _code_hash(code: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}:{code}".encode()).hexdigest()


# ---------------------------------------------------------------- sessions


def _secret() -> bytes:
    env = os.environ.get("UNIVERSITY_SESSION_SECRET")
    if env:
        return env.encode("utf-8")
    store = get_store()
    record = store.get("secret")
    if not record:
        record = {"value": secrets.token_urlsafe(48), "created": int(time.time())}
        store.put("secret", record)
    return record["value"].encode("utf-8")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_session(email: str, version: int) -> str:
    payload = {"e": email, "v": version, "exp": int(time.time()) + SESSION_DAYS * 86400}
    body = _b64(json.dumps(payload, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


@dataclass
class Session:
    email: str


def read_session(token: str | None) -> Session | None:
    if not token or "." not in token or not configured():
        return None
    body, _, sig = token.partition(".")
    good = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, good):
        return None
    try:
        payload = json.loads(_unb64(body))
    except (ValueError, json.JSONDecodeError):
        return None
    if payload.get("exp", 0) < time.time() or not is_allowed(payload.get("e", "")):
        return None
    account = get_store().get("account") or {}
    if payload.get("v") != account.get("version"):
        return None
    return Session(email=payload["e"])


# ---------------------------------------------------------------- email


def send_code_email(code: str) -> None:
    to = code_recipient()
    key = os.environ.get("RESEND_API_KEY")
    # Test mode: print the code to the server log instead of emailing it. Only for
    # local runs and throwaway test deployments that use a test email address.
    if os.environ.get("UNIVERSITY_DEV_CODES") == "1":
        print(f"[university] sign-in code for {to}: {code}", file=sys.stderr)
        _DEV_OUTBOX.append(code)
        return
    if not key:
        raise AuthError(503, "Email is not set up yet, so a code can't be sent.")
    sender = os.environ.get("UNIVERSITY_EMAIL_FROM", "Ali Hashmi Personal University <onboarding@resend.dev>")
    text = (
        f"Your Ali Hashmi Personal University code is {code}\n\n"
        "Type it on the sign-in page to set your password. It works for 15 minutes.\n\n"
        "If you didn't ask for this code, you can ignore this email. Nobody can sign in without your inbox."
    )
    html = (
        "<div style=\"font-family:Arial,sans-serif;font-size:15px;color:#16191f\">"
        "<p>Your Ali Hashmi Personal University code is</p>"
        f"<p style=\"font-size:30px;letter-spacing:6px;font-weight:bold\">{code}</p>"
        "<p>Type it on the sign-in page to set your password. It works for 15 minutes.</p>"
        "<p style=\"color:#5f6b7a\">If you didn't ask for this code, you can ignore this email.</p></div>"
    )
    body = json.dumps({"from": sender, "to": [to], "subject": f"Your university code: {code}", "text": text, "html": html}).encode()
    request = urllib.request.Request(
        "https://api.resend.com/emails",
        data=body,
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json", "User-Agent": "personal-university/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            if response.status >= 300:
                raise AuthError(502, "The email service didn't accept the code. Try again in a minute.")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:300]
        print(f"[university] resend error {exc.code}: {detail}", file=sys.stderr)
        raise AuthError(502, "The email service didn't accept the code. Try again in a minute.") from exc
    except urllib.error.URLError as exc:
        raise AuthError(502, "The email service couldn't be reached. Try again in a minute.") from exc


_DEV_OUTBOX: list[str] = []


# ---------------------------------------------------------------- flows


def request_code(email: str) -> dict[str, Any]:
    if not configured():
        raise AuthError(503, "The university isn't set up yet. UNIVERSITY_EMAIL is missing.")
    generic = {"ok": True, "sent_to": mask(code_recipient())}
    if not is_allowed(email):
        # Same answer either way, so the page never confirms who the owner is.
        return generic
    store = get_store()
    now = time.time()
    record = store.get("codes") or {}
    recent = [t for t in record.get("sent", []) if now - t < 3600]
    if recent and now - recent[-1] < CODE_GAP:
        raise AuthError(429, "A code was just sent. Wait a minute before asking for another.")
    if len(recent) >= CODES_PER_HOUR:
        raise AuthError(429, "Too many codes this hour. Try again later.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    salt = secrets.token_hex(8)
    send_code_email(code)
    recent.append(now)
    store.put("codes", {"sent": recent, "salt": salt, "hash": _code_hash(code, salt), "exp": now + CODE_TTL, "tries": 0})
    return generic


def _use_code(code: str) -> None:
    """Check an emailed code. A right code works once; wrong tries are counted."""
    store = get_store()
    record = store.get("codes") or {}
    now = time.time()
    if not record.get("hash") or record.get("exp", 0) < now or record.get("tries", 0) >= CODE_TRIES:
        raise AuthError(400, "That code has expired. Ask for a new one.")
    if not hmac.compare_digest(_code_hash((code or "").strip(), record.get("salt", "")), record["hash"]):
        record["tries"] = record.get("tries", 0) + 1
        store.put("codes", record)
        left = CODE_TRIES - record["tries"]
        raise AuthError(400, "That code isn't right." + (f" {left} tries left." if left > 0 else " Ask for a new one."))
    store.put("codes", {"sent": record.get("sent", [])})  # a code works once


def login_with_code(email: str, code: str) -> str:
    """Sign in with an emailed code instead of a password.

    This gives no more than the set-password and reset flows already do (a code
    holder can set a new password), but leaves any password and other devices as
    they are.
    """
    if not is_allowed(email):
        raise AuthError(400, "That code isn't right, or it has expired.")
    _use_code(code)
    store = get_store()
    account = store.get("account")
    if not account:
        account = {"version": 1, "failed": 0, "locked_until": 0}
        store.put("account", account)
    return make_session(_norm(email), int(account.get("version", 0)))


def set_password(email: str, code: str, password: str) -> str:
    if not is_allowed(email):
        raise AuthError(400, "That code isn't right, or it has expired.")
    if len(password or "") < MIN_PASSWORD:
        raise AuthError(400, f"Use at least {MIN_PASSWORD} characters.")
    store = get_store()
    now = time.time()
    _use_code(code)
    account = store.get("account") or {}
    version = int(account.get("version", 0)) + 1
    store.put("account", {"password": hash_password(password), "version": version, "changed": int(now), "failed": 0, "locked_until": 0})
    return make_session(_norm(email), version)


def login(email: str, password: str) -> str:
    store = get_store()
    account = store.get("account")
    if not is_allowed(email) or not account or not account.get("password"):
        raise AuthError(401, "Email or password isn't right.")
    now = time.time()
    if account.get("locked_until", 0) > now:
        minutes = int((account["locked_until"] - now) // 60) + 1
        raise AuthError(429, f"Too many wrong tries. Sign-in is paused for {minutes} more minutes, or reset your password by email.")
    if not check_password(password or "", account["password"]):
        account["failed"] = int(account.get("failed", 0)) + 1
        if account["failed"] >= LOGIN_TRIES:
            account["failed"] = 0
            account["locked_until"] = now + LOCK_SECONDS
        store.put("account", account)
        raise AuthError(401, "Email or password isn't right.")
    if account.get("failed") or account.get("locked_until"):
        account["failed"] = 0
        account["locked_until"] = 0
        store.put("account", account)
    return make_session(_norm(email), int(account["version"]))


def has_password() -> bool:
    account = get_store().get("account") or {}
    return bool(account.get("password"))
