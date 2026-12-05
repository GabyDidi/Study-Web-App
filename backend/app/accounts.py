"""Student accounts: checking what people type, password hashing, login sessions, and lockout.

Passwords: PBKDF2-SHA256 with a random salt per user (Python's standard library, nothing to install).
Sessions: a random token in an HttpOnly cookie. JavaScript on the page cannot read it, so a script
injected into a page could not steal it. The database stores only the token's SHA-256.
"""
import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .db import get_db
from .models import User, UserSession

COOKIE = "hub_session"
RESERVED_NAMES = re.compile(r"^(admin|administrator|moderator|mod|staff|mtu|support|anonymous|sample student|system)$", re.I)
NAME_RE = re.compile(r"^[A-Za-z0-9 ._'-]+$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
COMMON_PASSWORDS = re.compile(r"^(password|12345678|123456789|qwerty123|mtu12345)", re.I)


# ---------- cleaning and checking input ----------
def clean_email(v: str) -> str:
    return (v or "").strip().lower()


def clean_matric(v: str) -> str:
    return (v or "").strip().upper()


def clean_name(v: str) -> str:
    return " ".join((v or "").split())


def check_email(email: str, domains: list[str]) -> str:
    if not email:
        return "Enter your school email."
    if len(email) > 120 or not EMAIL_RE.match(email):
        return "That email address does not look right."
    domain = email.rsplit("@", 1)[1]
    if not any(domain == d or domain.endswith("." + d) for d in domains):
        return f"Use your MTU school email (it ends with @{domains[0]})."
    return ""


def check_matric(matric: str, pattern: str) -> str:
    if not matric:
        return "Enter your matric number."
    return "" if re.fullmatch(pattern, matric) else "That matric number does not look right."


def check_name(name: str) -> str:
    if not name:
        return "Choose a display name. This is what other students see."
    if not 2 <= len(name) <= 30:
        return "Your display name should be 2 to 30 characters."
    if not NAME_RE.match(name):
        return "Use only letters, numbers, spaces and . _ ' - in your display name."
    if RESERVED_NAMES.match(name):
        return "That name is reserved, so nobody can pretend to be staff. Please pick another."
    return ""


def check_password(pw: str, email: str = "", matric: str = "") -> str:
    if len(pw) < 8:
        return "Your password needs at least 8 characters."
    if len(pw) > 128:
        return "That password is too long (128 characters at most)."
    low = pw.lower()
    if (email and email.split("@")[0] in low) or (matric and matric.lower() in low):
        return "Do not put your email name or matric number in your password."
    if len(set(pw)) == 1 or COMMON_PASSWORDS.match(pw):
        return "That password is too easy to guess. Try a short phrase."
    return ""


def bad_request(message: str) -> HTTPException:
    return HTTPException(422, message)


# ---------- password hashing ----------
def hash_password(pw: str, iterations: int) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        algo, iters, salt_hex, hash_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt_hex), int(iters))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(digest.hex(), hash_hex)   # same time whether it matches early or late


def burn_time(iterations: int) -> None:
    """When nobody has that email, still do one full hash, so the answer takes the same time
    and response timing cannot reveal which emails are registered."""
    hashlib.pbkdf2_hmac("sha256", b"x", b"0" * 16, iterations)


# ---------- sessions ----------
def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start_session(db: Session, request: Request, response: Response, user: User) -> None:
    settings = request.app.state.settings
    token = secrets.token_urlsafe(32)
    db.add(UserSession(user_id=user.id, token_hash=_token_hash(token),
                       expires_at=datetime.now(timezone.utc) + timedelta(days=settings.session_days)))
    db.commit()
    response.set_cookie(COOKIE, token, max_age=settings.session_days * 86400, httponly=True,
                        samesite="lax", secure=settings.cookie_secure, path="/")


def end_session(db: Session, request: Request, response: Response) -> None:
    token = request.cookies.get(COOKIE)
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
        db.commit()
    response.delete_cookie(COOKIE, path="/", samesite="lax", secure=request.app.state.settings.cookie_secure,
                           httponly=True)


def end_other_sessions(db: Session, request: Request, user: User) -> None:
    """After a password change, log out every OTHER device."""
    token = request.cookies.get(COOKIE) or ""
    db.execute(delete(UserSession).where(UserSession.user_id == user.id,
                                         UserSession.token_hash != _token_hash(token)))
    db.commit()


def optional_user(request: Request, db: Annotated[Session, Depends(get_db)]) -> User | None:
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 100:
        return None
    s = db.scalar(select(UserSession).where(UserSession.token_hash == _token_hash(token)))
    if s is None:
        return None
    expires = s.expires_at if s.expires_at.tzinfo else s.expires_at.replace(tzinfo=timezone.utc)
    if expires <= datetime.now(timezone.utc):
        db.delete(s)
        db.commit()
        return None
    user = db.get(User, s.user_id)
    request.state.user = user    # lets the rate limiter count per account
    return user


def require_user(user: Annotated[User | None, Depends(optional_user)]) -> User:
    if user is None:
        raise HTTPException(401, "Please log in first.")
    return user


# ---------- too many wrong passwords ----------
class LoginGuard:
    """After MAX_FAILED_LOGINS wrong passwords for one account, refuse logins for LOGIN_LOCK_SECONDS.
    In memory, so it resets when the server restarts (fine for one server)."""

    def __init__(self) -> None:
        self._fails: dict[str, int] = {}
        self._until: dict[str, float] = {}

    def wait_seconds(self, key: str) -> int:
        left = self._until.get(key, 0) - time.monotonic()
        return int(left) + 1 if left > 0 else 0

    def failed(self, key: str, limit: int, lock: int) -> None:
        self._fails[key] = self._fails.get(key, 0) + 1
        if self._fails[key] >= limit:
            self._fails[key] = 0
            self._until[key] = time.monotonic() + lock

    def succeeded(self, key: str) -> None:
        self._fails.pop(key, None)
        self._until.pop(key, None)
