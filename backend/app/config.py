"""Settings, read from environment variables (see .env.example)."""
import os
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str = "") -> list[str]:
    return [x.strip() for x in os.environ.get(name, default).split(",") if x.strip()]


@dataclass
class Settings:
    # SQLite by default. For Postgres use e.g. postgresql+psycopg://user:pass@host/db
    database_url: str = field(default_factory=lambda: os.environ.get(
        "DATABASE_URL", f"sqlite:///{BASE_DIR / 'studyhub.db'}"))

    # Admin API key for moderation endpoints. If empty, admin endpoints are disabled.
    admin_key: str = field(default_factory=lambda: os.environ.get("ADMIN_KEY", ""))

    # Origins allowed to call the API from a browser (the site that hosts the frontend).
    cors_origins: list[str] = field(default_factory=lambda: _list(
        "CORS_ORIGINS", "http://localhost:5500,http://127.0.0.1:5500,http://localhost:8000"))

    # Mirrors HUB.SHOW_SAMPLES in data.js: seed and show the "Sample" posts/papers.
    show_samples: bool = field(default_factory=lambda: _bool("SHOW_SAMPLES", True))

    # Where uploaded past-question files are stored.
    upload_dir: Path = field(default_factory=lambda: Path(os.environ.get(
        "UPLOAD_DIR", str(BASE_DIR / "uploads"))))
    max_upload_mb: int = field(default_factory=lambda: int(os.environ.get("MAX_UPLOAD_MB", "10")))

    # If set, the API also serves the static frontend from this folder at "/".
    frontend_dir: str = field(default_factory=lambda: os.environ.get("FRONTEND_DIR", ""))

    # Rate limiting for posts, replies, votes and uploads, per minute. 0 disables.
    # Logged-in students are counted per ACCOUNT (campus Wi-Fi puts many students behind one IP);
    # visitors who are not logged in are still counted per IP.
    rate_limit_writes_per_min: int = field(default_factory=lambda: int(os.environ.get(
        "RATE_LIMIT_WRITES_PER_MIN", "10")))

    # ---- Student accounts ----
    # The school email must end with one of these (sub-domains such as student.mtu.edu.ng also count).
    allowed_email_domains: list[str] = field(default_factory=lambda: _list("ALLOWED_EMAIL_DOMAINS", "mtu.edu.ng"))
    # Matric number format. Tighten once the exact MTU format is confirmed.
    matric_pattern: str = field(default_factory=lambda: os.environ.get("MATRIC_PATTERN", r"^[A-Za-z0-9/-]{6,20}$"))
    # PBKDF2-SHA256 rounds for password hashing (higher = slower to guess, slower to log in).
    password_iterations: int = field(default_factory=lambda: int(os.environ.get("PASSWORD_ITERATIONS", "390000")))
    session_days: int = field(default_factory=lambda: int(os.environ.get("SESSION_DAYS", "30")))
    # Set to true when the site runs on https, so the login cookie is never sent over plain http.
    cookie_secure: bool = field(default_factory=lambda: _bool("COOKIE_SECURE", False))
    max_failed_logins: int = field(default_factory=lambda: int(os.environ.get("MAX_FAILED_LOGINS", "5")))
    login_lock_seconds: int = field(default_factory=lambda: int(os.environ.get("LOGIN_LOCK_SECONDS", "60")))

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024


def get_settings() -> Settings:
    return Settings()
