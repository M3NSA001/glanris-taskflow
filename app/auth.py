"""Password hashing, sessions and simple login rate limiting."""
import hashlib
import secrets
import time
from collections import defaultdict, deque
from datetime import timedelta

import bcrypt

from .db import Session as DbSession, utcnow

SESSION_COOKIE = "tf_session"
SESSION_DAYS = 7
BCRYPT_ROUNDS = 12


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db, user_id: int) -> str:
    """Store only a hash of the token, so a database leak cannot be used to sign in."""
    token = secrets.token_urlsafe(32)
    db.add(DbSession(token_hash=_hash_token(token), user_id=user_id,
                     expires_at=utcnow() + timedelta(days=SESSION_DAYS)))
    db.commit()
    return token


def user_for_token(db, token: str | None):
    if not token:
        return None
    row = db.query(DbSession).filter_by(token_hash=_hash_token(token)).first()
    if row is None:
        return None
    expires = row.expires_at
    if expires.tzinfo is None:  # SQLite returns naive datetimes
        from datetime import timezone
        expires = expires.replace(tzinfo=timezone.utc)
    if expires < utcnow():
        db.delete(row)
        db.commit()
        return None
    return row.user


def delete_session(db, token: str | None) -> None:
    if token:
        db.query(DbSession).filter_by(token_hash=_hash_token(token)).delete()
        db.commit()


class LoginLimiter:
    """Allows a few failed logins per email in a time window, then asks the user to wait."""

    def __init__(self, max_failures: int = 5, window_seconds: int = 900):
        self.max_failures = max_failures
        self.window = window_seconds
        self._failures: dict[str, deque] = defaultdict(deque)

    def _prune(self, key: str) -> deque:
        q = self._failures[key]
        cutoff = time.monotonic() - self.window
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def blocked(self, key: str) -> bool:
        return len(self._prune(key)) >= self.max_failures

    def fail(self, key: str) -> None:
        self._prune(key).append(time.monotonic())

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)


limiter = LoginLimiter()
