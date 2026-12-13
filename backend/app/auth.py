"""Simple accounts: an optional PIN per lifter, and login tokens.

A lifter without a PIN stays open, as before. A lifter with a PIN needs a token from logging in to read or
change their log. This keeps lifters who share one Spotter server out of each other's data; it is not meant
to protect anything sensitive (a 4-8 digit PIN over the local network or Tailscale).
"""
import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone

ITERATIONS = 200_000
TOKEN_DAYS = 30
MAX_TRIES = 5          # wrong PINs in a row before a lifter is locked out for a while
LOCKOUT_SECONDS = 60


def hash_pin(pin: str, salt: bytes | None = None) -> str:
    """PBKDF2-SHA256 with a random salt, stored as 'pbkdf2$iterations$salt$hash'."""
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", pin.encode(), salt, ITERATIONS)
    return f"pbkdf2${ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_pin(pin: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), int(iterations))
    return hmac.compare_digest(check.hex(), digest)


def new_token() -> str:
    return secrets.token_urlsafe(32)


def token_expired(created_at: datetime) -> bool:
    if created_at.tzinfo is None:  # SQLite hands datetimes back without a zone; they are stored in UTC
        created_at = created_at.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - created_at > timedelta(days=TOKEN_DAYS)


# Wrong-PIN counter per lifter, kept in memory (a restart resets it).
_failures: dict[int, tuple[int, float]] = {}


def locked_for(user_id: int) -> int:
    """Seconds left on a lockout, or 0."""
    count, last = _failures.get(user_id, (0, 0.0))
    left = LOCKOUT_SECONDS - (time.time() - last)
    return int(left) + 1 if count >= MAX_TRIES and left > 0 else 0


def record_attempt(user_id: int, ok: bool) -> None:
    if ok:
        _failures.pop(user_id, None)
        return
    count, last = _failures.get(user_id, (0, 0.0))
    if time.time() - last > LOCKOUT_SECONDS:
        count = 0
    _failures[user_id] = (count + 1, time.time())
