from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .. import catalog
from ..accounts import optional_user
from ..db import get_db
from ..models import HelpfulVote, Post, Reply, User
from ..schemas import (CategoryList, CategoryOut, HelpfulOut, PostCreate, PostList, PostOut,
                       ReplyCreate, ReplyOut, to_ms)
from ..security import optional_client_id, required_client_id, write_rate_limit

router = APIRouter(prefix="/api", tags=["discussion"])

DB = Annotated[Session, Depends(get_db)]
MaybeUser = Annotated[User | None, Depends(optional_user)]


def author_name(db: Session, user: User | None, typed: str) -> str:
    """Logged in: always your display name. Not logged in: the typed name, but never a name that
    belongs to a registered student, so nobody can post pretending to be them."""
    if user is not None:
        return user.display_name
    name = " ".join((typed or "").split())
    if not name:
        return "Anonymous"
    if db.scalar(select(User.id).where(User.display_key == name.lower())):
        raise HTTPException(409, "That name belongs to a registered student. Log in to post as yourself, "
                                 "or leave the name empty to post as Anonymous.")
    return name


def reply_out(r: Reply) -> ReplyOut:
    return ReplyOut(id=r.id, author=r.author, time=to_ms(r.created_at), body=r.body)


def post_out(p: Post, liked: bool = False) -> PostOut:
    return PostOut(
        id=p.id, cat=p.cat, title=p.title, body=p.body, author=p.author, time=to_ms(p.created_at),
        helpful=p.helpful, eventDate=p.event_date, replyCount=p.reply_count,
        replies=[reply_out(r) for r in p.replies], likedByMe=liked, sample=p.is_sample)


def _visible(request: Request):
    """Hide sample posts when SHOW_SAMPLES is off."""
    return [] if request.app.state.settings.show_samples else [Post.is_sample.is_(False)]


def _get_post_or_404(db: Session, post_id: int) -> Post:
    post = db.get(Post, post_id)
    if post is None:
        raise HTTPException(404, "Post not found.")
    return post


@router.get("/discussion/categories", response_model=CategoryList)
def list_categories(request: Request, db: DB):
    """Categories with post counts (the numbers next to each category button)."""
    rows = db.execute(select(Post.cat, func.count()).where(*_visible(request)).group_by(Post.cat)).all()
    counts = dict(rows)
    cats = [CategoryOut(**c, count=counts.get(c["id"], 0)) for c in catalog.CATEGORIES]
    return CategoryList(total=sum(counts.values()), categories=cats)


@router.get("/posts", response_model=PostList)
def list_posts(
    request: Request, db: DB,
    client_id: Annotated[str | None, Depends(optional_client_id)],
    cat: Annotated[str | None, Query(description="category id, omit for all")] = None,
    q: Annotated[str | None, Query(max_length=100, description="search title and body")] = None,
    sort: Literal["new", "helpful", "replies"] = "new",
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    if cat is not None and cat != "all" and cat not in catalog.CATEGORY_IDS:
        raise HTTPException(422, "Unknown category.")

    conds = _visible(request)
    if cat and cat != "all":
        conds.append(Post.cat == cat)
    if q and q.strip():
        term = q.strip().lower()
        conds.append(func.lower(Post.title).contains(term, autoescape=True)
                     | func.lower(Post.body).contains(term, autoescape=True))

    order = {
        "new": [Post.created_at.desc(), Post.id.desc()],
        "helpful": [Post.helpful.desc(), Post.created_at.desc(), Post.id.desc()],
        "replies": [Post.reply_count.desc(), Post.created_at.desc(), Post.id.desc()],
    }[sort]

    total = db.scalar(select(func.count()).select_from(Post).where(*conds)) or 0
    posts = db.scalars(select(Post).where(*conds).order_by(*order).limit(limit).offset(offset)
                       .options(selectinload(Post.replies))).all()

    liked: set[int] = set()
    if client_id and posts:
        liked = set(db.scalars(select(HelpfulVote.post_id).where(
            HelpfulVote.client_id == client_id, HelpfulVote.post_id.in_([p.id for p in posts]))))

    return PostList(items=[post_out(p, p.id in liked) for p in posts], total=total, limit=limit, offset=offset)


@router.post("/posts", response_model=PostOut, status_code=201, dependencies=[Depends(write_rate_limit)])
def create_post(data: PostCreate, db: DB, user: MaybeUser):
    post = Post(
        cat=data.cat, title=data.title, body=data.body,
        author=author_name(db, user, data.author),
        # Same rule as the frontend: only event posts keep a date.
        event_date=data.event_date if data.cat == "events" else "",
    )
    db.add(post)
    db.commit()
    db.refresh(post)
    return post_out(post)


@router.get("/posts/{post_id}", response_model=PostOut)
def get_post(post_id: int, db: DB, client_id: Annotated[str | None, Depends(optional_client_id)]):
    post = _get_post_or_404(db, post_id)
    liked = bool(client_id and db.scalar(select(HelpfulVote.id).where(
        HelpfulVote.post_id == post_id, HelpfulVote.client_id == client_id)))
    return post_out(post, liked)


@router.post("/posts/{post_id}/replies", response_model=ReplyOut, status_code=201,
             dependencies=[Depends(write_rate_limit)])
def create_reply(post_id: int, data: ReplyCreate, db: DB, user: MaybeUser):
    _get_post_or_404(db, post_id)
    reply = Reply(post_id=post_id, body=data.body, author=author_name(db, user, data.author))
    db.add(reply)
    # Atomic increment: safe if two replies arrive at the same moment.
    db.execute(update(Post).where(Post.id == post_id).values(reply_count=Post.reply_count + 1))
    db.commit()
    db.refresh(reply)
    return reply_out(reply)


@router.put("/posts/{post_id}/helpful", response_model=HelpfulOut, dependencies=[Depends(write_rate_limit)])
def mark_helpful(post_id: int, db: DB, client_id: Annotated[str, Depends(required_client_id)]):
    """Idempotent: calling it twice still counts once per client."""
    _get_post_or_404(db, post_id)
    try:
        db.add(HelpfulVote(post_id=post_id, client_id=client_id))
        db.flush()
    except IntegrityError:
        db.rollback()  # this client already voted; nothing to change
    else:
        db.execute(update(Post).where(Post.id == post_id).values(helpful=Post.helpful + 1))
        db.commit()
    return HelpfulOut(helpful=db.scalar(select(Post.helpful).where(Post.id == post_id)), likedByMe=True)


@router.delete("/posts/{post_id}/helpful", response_model=HelpfulOut, dependencies=[Depends(write_rate_limit)])
def unmark_helpful(post_id: int, db: DB, client_id: Annotated[str, Depends(required_client_id)]):
    _get_post_or_404(db, post_id)
    removed = db.execute(delete(HelpfulVote).where(
        HelpfulVote.post_id == post_id, HelpfulVote.client_id == client_id)).rowcount
    if removed:
        db.execute(update(Post).where(Post.id == post_id, Post.helpful > 0).values(helpful=Post.helpful - 1))
    db.commit()
    return HelpfulOut(helpful=db.scalar(select(Post.helpful).where(Post.id == post_id)), likedByMe=False)
