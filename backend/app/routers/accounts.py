"""Account endpoints: sign up, log in, log out, profile, password, delete, and saved items."""
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .. import accounts as A
from ..db import get_db
from ..models import SavedItem, User
from ..schemas import to_ms
from ..security import RateLimiter

router = APIRouter(prefix="/api", tags=["accounts"])
DB = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(A.require_user)]

KINDS = ("pq", "course", "book", "site", "post")
MAX_SAVED = 500


# ---------- shapes of the data going in and out ----------
class SignupIn(BaseModel):
    email: str = Field(max_length=200)
    matric: str = Field(max_length=40)
    displayName: str = Field(max_length=60)
    password: str = Field(max_length=200)


class LoginIn(BaseModel):
    identifier: str = Field(max_length=200, description="school email or matric number")
    password: str = Field(max_length=200)


class NameIn(BaseModel):
    displayName: str = Field(max_length=60)


class PasswordIn(BaseModel):
    current: str = Field(max_length=200)
    new: str = Field(max_length=200)


class ConfirmIn(BaseModel):
    password: str = Field(max_length=200)


class UserOut(BaseModel):
    id: int
    email: str
    matric: str
    displayName: str
    created: int


class SavedIn(BaseModel):
    kind: Literal["pq", "course", "book", "site", "post"]
    id: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=300)
    subtitle: str = Field(default="", max_length=400)
    url: str = Field(default="", max_length=500)


class SavedOut(BaseModel):
    kind: str
    id: str
    title: str
    subtitle: str
    url: str
    savedAt: int


class SavedList(BaseModel):
    items: list[SavedOut]


def user_out(u: User) -> UserOut:
    return UserOut(id=u.id, email=u.email, matric=u.matric, displayName=u.display_name, created=to_ms(u.created_at))


def saved_out(s: SavedItem) -> SavedOut:
    return SavedOut(kind=s.kind, id=s.item_id, title=s.title, subtitle=s.subtitle, url=s.url, savedAt=to_ms(s.saved_at))


def _short(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _safe_url(url: str) -> str:
    """Only web links or our own pages, so a saved item can never hold a javascript: link."""
    import re
    url = url.strip()
    if re.match(r"^https?://", url, re.I) or re.fullmatch(r"[a-z-]+\.html(#[A-Za-z0-9_-]*)?", url):
        return url
    return ""


def _auth_rate_limit(request: Request) -> None:
    """Sign-up and log-in attempts per IP: generous (campus Wi-Fi shares IPs), but stops floods."""
    limiter: RateLimiter = request.app.state.auth_limiter
    ip = request.client.host if request.client else "unknown"
    if not limiter.check(ip, 60):
        raise HTTPException(429, "Too many attempts. Please wait a minute and try again.", headers={"Retry-After": "60"})


# ---------- sign up / log in / log out ----------
@router.post("/auth/signup", response_model=UserOut, status_code=201, dependencies=[Depends(_auth_rate_limit)])
def signup(data: SignupIn, request: Request, response: Response, db: DB):
    s = request.app.state.settings
    email, matric, name = A.clean_email(data.email), A.clean_matric(data.matric), A.clean_name(data.displayName)
    problem = (A.check_email(email, s.allowed_email_domains) or A.check_matric(matric, s.matric_pattern)
               or A.check_name(name) or A.check_password(data.password, email, matric))
    if problem:
        raise A.bad_request(problem)
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists. Log in instead.")
    if db.scalar(select(User.id).where(User.matric == matric)):
        raise HTTPException(409, "An account with this matric number already exists.")
    if db.scalar(select(User.id).where(User.display_key == name.lower())):
        raise HTTPException(409, "Another student already uses that display name. Please pick another.")
    user = User(email=email, matric=matric, display_name=name, display_key=name.lower(),
                password_hash=A.hash_password(data.password, s.password_iterations))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:   # two sign-ups with the same details at the same moment
        db.rollback()
        raise HTTPException(409, "An account with these details already exists.")
    db.refresh(user)
    A.start_session(db, request, response, user)
    return user_out(user)


@router.post("/auth/login", response_model=UserOut, dependencies=[Depends(_auth_rate_limit)])
def login(data: LoginIn, request: Request, response: Response, db: DB):
    s = request.app.state.settings
    guard: A.LoginGuard = request.app.state.login_guard
    ident = data.identifier.strip()
    key = A.clean_email(ident) if "@" in ident else A.clean_matric(ident)
    wait = guard.wait_seconds(key)
    if wait:
        raise HTTPException(429, f"Too many wrong tries. Please wait {wait} seconds and try again.")
    user = db.scalar(select(User).where(User.email == key if "@" in ident else User.matric == key))
    # The same message whether the account exists or not, so nobody can probe for accounts.
    wrong = "That email/matric number and password do not match an account."
    if user is None:
        A.burn_time(s.password_iterations)
        guard.failed(key, s.max_failed_logins, s.login_lock_seconds)
        raise HTTPException(401, wrong)
    if not A.verify_password(data.password, user.password_hash):
        guard.failed(key, s.max_failed_logins, s.login_lock_seconds)
        raise HTTPException(401, wrong)
    guard.succeeded(key)
    A.start_session(db, request, response, user)
    return user_out(user)


@router.post("/auth/logout", status_code=204)
def logout(request: Request, response: Response, db: DB):
    A.end_session(db, request, response)
    response.status_code = 204
    return response


class StatusOut(BaseModel):
    user: UserOut | None


@router.get("/auth/status", response_model=StatusOut)
def status(user: Annotated[User | None, Depends(A.optional_user)]):
    """Who is logged in, or null. Always 200, so pages can ask without an error showing in the console."""
    return StatusOut(user=user_out(user) if user else None)


# ---------- my profile ----------
@router.get("/me", response_model=UserOut)
def me(user: CurrentUser):
    return user_out(user)


@router.put("/me/name", response_model=UserOut)
def change_name(data: NameIn, user: CurrentUser, db: DB):
    name = A.clean_name(data.displayName)
    problem = A.check_name(name)
    if problem:
        raise A.bad_request(problem)
    taken = db.scalar(select(User.id).where(User.display_key == name.lower(), User.id != user.id))
    if taken:
        raise HTTPException(409, "Another student already uses that display name. Please pick another.")
    user.display_name, user.display_key = name, name.lower()
    db.commit()
    return user_out(user)


@router.post("/me/password", status_code=204)
def change_password(data: PasswordIn, request: Request, user: CurrentUser, db: DB):
    if not A.verify_password(data.current, user.password_hash):
        raise HTTPException(403, "Your current password is not right.")
    problem = A.check_password(data.new, user.email, user.matric)
    if problem:
        raise A.bad_request(problem)
    user.password_hash = A.hash_password(data.new, request.app.state.settings.password_iterations)
    db.commit()
    A.end_other_sessions(db, request, user)   # anyone else logged in as you is logged out
    return Response(status_code=204)


@router.post("/me/delete", status_code=204)
def delete_account(data: ConfirmIn, request: Request, response: Response, user: CurrentUser, db: DB):
    """POST with the password (not DELETE) so the password travels in the request body."""
    if not A.verify_password(data.password, user.password_hash):
        raise HTTPException(403, "That password is not right, so nothing was deleted.")
    db.delete(user)          # sessions and saved items go with it; posts stay on the board
    db.commit()
    response.delete_cookie(A.COOKIE, path="/")
    response.status_code = 204
    return response


# ---------- saved items ----------
def _saved_rate_limit(request: Request, user: CurrentUser) -> None:
    if not request.app.state.limiter.check(f"saved:{user.id}", 120):
        raise HTTPException(429, "Too many requests. Please wait a minute and try again.", headers={"Retry-After": "60"})


@router.get("/me/saved", response_model=SavedList)
def list_saved(user: CurrentUser, db: DB, kind: Literal["all", "pq", "course", "book", "site", "post"] = "all"):
    conds = [SavedItem.user_id == user.id]
    if kind != "all":
        conds.append(SavedItem.kind == kind)
    rows = db.scalars(select(SavedItem).where(*conds).order_by(SavedItem.saved_at.desc(), SavedItem.id.desc())).all()
    return SavedList(items=[saved_out(r) for r in rows])


@router.put("/me/saved", response_model=SavedOut, dependencies=[Depends(_saved_rate_limit)])
def save_item(data: SavedIn, user: CurrentUser, db: DB):
    """Idempotent: saving the same item twice keeps one copy."""
    existing = db.scalar(select(SavedItem).where(SavedItem.user_id == user.id, SavedItem.kind == data.kind,
                                                 SavedItem.item_id == data.id))
    if existing:
        return saved_out(existing)
    count = db.scalar(select(func.count()).select_from(SavedItem).where(SavedItem.user_id == user.id)) or 0
    if count >= MAX_SAVED:
        raise HTTPException(409, f"You have saved {MAX_SAVED} items. Remove some first.")
    item = SavedItem(user_id=user.id, kind=data.kind, item_id=data.id, title=_short(data.title.strip(), 140),
                     subtitle=_short(data.subtitle.strip(), 200), url=_safe_url(data.url))
    db.add(item)
    try:
        db.commit()
    except IntegrityError:   # saved twice at the same moment
        db.rollback()
        item = db.scalar(select(SavedItem).where(SavedItem.user_id == user.id, SavedItem.kind == data.kind,
                                                 SavedItem.item_id == data.id))
    return saved_out(item)


@router.delete("/me/saved", status_code=204, dependencies=[Depends(_saved_rate_limit)])
def remove_saved(user: CurrentUser, db: DB,
                 kind: Annotated[Literal["pq", "course", "book", "site", "post"], Query()],
                 id: Annotated[str, Query(min_length=1, max_length=500)]):
    """The id goes in the query string because course and site ids are web addresses (they contain '/')."""
    db.execute(delete(SavedItem).where(SavedItem.user_id == user.id, SavedItem.kind == kind, SavedItem.item_id == id))
    db.commit()
    return Response(status_code=204)
