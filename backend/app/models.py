from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Post(Base):
    __tablename__ = "posts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    cat: Mapped[str] = mapped_column(String(32), index=True)
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(1000))
    author: Mapped[str] = mapped_column(String(30), default="Anonymous")
    event_date: Mapped[str] = mapped_column(String(10), default="")  # 'YYYY-MM-DD' or ''
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    # Denormalised counters so sorting by "helpful" / "replies" is a plain ORDER BY.
    helpful: Mapped[int] = mapped_column(Integer, default=0)
    reply_count: Mapped[int] = mapped_column(Integer, default=0)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)

    replies: Mapped[list["Reply"]] = relationship(
        back_populates="post", cascade="all, delete-orphan", order_by="Reply.created_at, Reply.id")
    votes: Mapped[list["HelpfulVote"]] = relationship(cascade="all, delete-orphan")


class Reply(Base):
    __tablename__ = "replies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), index=True)
    author: Mapped[str] = mapped_column(String(30), default="Anonymous")
    body: Mapped[str] = mapped_column(String(600))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    post: Mapped[Post] = relationship(back_populates="replies")


class HelpfulVote(Base):
    """One 'Helpful' per anonymous client per post (client_id comes from the X-Client-Id header)."""
    __tablename__ = "helpful_votes"
    __table_args__ = (UniqueConstraint("post_id", "client_id", name="uq_vote_post_client"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(ForeignKey("posts.id", ondelete="CASCADE"), index=True)
    client_id: Mapped[str] = mapped_column(String(64))


class PastQuestion(Base):
    __tablename__ = "past_questions"
    __table_args__ = (Index("ix_pq_filter", "status", "level", "college", "department"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    level: Mapped[str] = mapped_column(String(3))
    college: Mapped[str] = mapped_column(String(8))
    department: Mapped[str] = mapped_column(String(80))
    program: Mapped[str] = mapped_column(String(120))
    code: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(120))
    session: Mapped[str] = mapped_column(String(9))   # '2023/2024'
    semester: Mapped[str] = mapped_column(String(6))  # 'First' | 'Second'
    external_url: Mapped[str] = mapped_column(String(500), default="")
    file_name: Mapped[str] = mapped_column(String(64), default="")  # stored name inside UPLOAD_DIR
    # 'pending' = uploaded by a student, waiting for an admin; 'approved' = public.
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)
    is_sample: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


# ---------------------------------------------------------------------------
# Student accounts (added with the account feature). These are NEW tables, so
# create_all() adds them to an existing database without touching the old ones.
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True, index=True)        # stored lower-case
    matric: Mapped[str] = mapped_column(String(20), unique=True, index=True)        # stored upper-case
    display_name: Mapped[str] = mapped_column(String(30))
    display_key: Mapped[str] = mapped_column(String(30), unique=True, index=True)   # lower-case, for uniqueness
    password_hash: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    sessions: Mapped[list["UserSession"]] = relationship(cascade="all, delete-orphan")
    saved: Mapped[list["SavedItem"]] = relationship(cascade="all, delete-orphan")


class UserSession(Base):
    """A login. The browser holds a random token in an HttpOnly cookie; only its SHA-256 is stored here,
    so a copy of the database cannot be used to log in as anyone."""
    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SavedItem(Base):
    """A bookmark: a past question, course, textbook, learning site or discussion post."""
    __tablename__ = "saved_items"
    __table_args__ = (UniqueConstraint("user_id", "kind", "item_id", name="uq_saved_user_item"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(8))          # pq | course | book | site | post
    item_id: Mapped[str] = mapped_column(String(500))     # a number, or a web address for courses/sites
    title: Mapped[str] = mapped_column(String(140))
    subtitle: Mapped[str] = mapped_column(String(200), default="")
    url: Mapped[str] = mapped_column(String(500), default="")
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
