"""The private patient link: a long code that only the server can produce.

The code is an HMAC of the visit and its link version under PATIENT_LINK_SECRET, so a retried
request gets the same link without the code ever being stored. Only its hash is saved.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from datetime import date, datetime, time, timedelta

MIN_SECRET_LENGTH = 32


class WeakSecret(RuntimeError):
    pass


def check_secret(secret: str | None) -> str:
    """Refuse a missing, short or placeholder secret. The message never includes the value."""
    if not secret or secret.strip() == "change-me" or len(secret) < MIN_SECRET_LENGTH:
        raise WeakSecret(f"PATIENT_LINK_SECRET in .env must be random text of at least "
                         f"{MIN_SECRET_LENGTH} characters, not the placeholder")
    return secret


def code(secret: str, visit_id: str, version: int) -> str:
    digest = hmac.new(secret.encode(), f"{visit_id}:{version}".encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def hash_code(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def expires_at(day: date) -> datetime:
    """The link works through the visit day (hospital time)."""
    return datetime.combine(day + timedelta(days=1), time())
