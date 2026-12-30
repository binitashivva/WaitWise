"""Staff accounts, logins and sessions."""

from __future__ import annotations

import hashlib
import logging
import re
import secrets
import threading
from dataclasses import dataclass
from datetime import timedelta

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from sqlalchemy import select, update

from src.backend import clock
from src.backend.actions import ActionRejected
from src.backend.models import AdminAudit, Doctor, Session, User

log = logging.getLogger(__name__)

ROLES = ("Reception", "Nurse", "Doctor", "Admin")
USERNAME = r"^[a-z0-9._-]{3,64}$"
MAX_PASSWORD_LENGTH = 128


class LoginFailed(Exception):
    """Deliberately says nothing about why."""


class TooManyAttempts(Exception):
    """Too many failures from one address."""


@dataclass(frozen=True)
class Identity:
    user_id: int
    username: str
    role: str
    doctor_id: str | None
    csrf_token: str


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def csrf_for(token: str) -> str:
    """Derived from the session token, so it can be given again after a page reload; the token
    itself cannot be recovered from it."""
    return _hash("csrf:" + token)


class Accounts:
    def __init__(self, sessions, cfg: dict):
        self.sessions = sessions
        self.session_cfg, self.login_cfg = cfg["sessions"], cfg["logins"]
        self._hasher = PasswordHasher()
        self._no_user_hash = self._hasher.hash(secrets.token_urlsafe(32))
        self._failures: dict[str, list] = {}          # per address, this process only
        self._failure_guard = threading.Lock()
        self._admin_guard = threading.Lock()          # so two changes cannot remove every admin

    # ----- logging in and out --------------------------------------------------------------

    def login(self, username: str, password: str, address: str) -> tuple[str, Identity]:
        now = clock.to_db(clock.now())
        window = timedelta(minutes=self.login_cfg["window_minutes"])
        with self._failure_guard:
            recent = [at for at in self._failures.get(address, []) if now - at < window]
            self._failures[address] = recent
            if len(recent) >= self.login_cfg["address_max_failures"]:
                raise TooManyAttempts
        token = None
        with self.sessions.begin() as session:
            user = session.scalar(select(User).where(User.username == username.strip().lower())
                                  .with_for_update())
            locked = bool(user and user.locked_until and now < user.locked_until)
            usable = user is not None and user.active and not locked
            # Always verify something, so that every refusal takes about as long.
            correct = self._verify(user.password_hash if usable else self._no_user_hash, password)
            if usable and correct:
                user.failed_logins, user.first_failed_at, user.locked_until = 0, None, None
                token = secrets.token_urlsafe(32)
                session.add(Session(
                    token_hash=_hash(token), user_id=user.id, csrf_hash=_hash(csrf_for(token)),
                    created_at=now, last_seen_at=now,
                    expires_at=now + timedelta(hours=self.session_cfg["max_hours"])))
                who = Identity(user.id, user.username, user.role, user.doctor_id,
                               csrf_for(token))
            elif usable:
                self._count_failure(user, now, window)
        if token is None:
            with self._failure_guard:
                self._failures.setdefault(address, []).append(now)
            raise LoginFailed
        return token, who

    def _count_failure(self, user: User, now, window: timedelta) -> None:
        if user.first_failed_at is None or now - user.first_failed_at >= window:
            user.failed_logins, user.first_failed_at = 0, now
        user.failed_logins += 1
        if user.failed_logins >= self.login_cfg["max_failures"]:
            user.locked_until = now + timedelta(minutes=self.login_cfg["lock_minutes"])
            user.failed_logins, user.first_failed_at = 0, None
            log.warning("account %s locked after repeated failed logins", user.id)

    def _verify(self, stored: str, password: str) -> bool:
        try:
            return self._hasher.verify(stored, password)
        except (Argon2Error, InvalidHashError):
            return False

    def identify(self, token: str | None, real: bool = True) -> Identity | None:
        """The user of a live session. `real`: whether this use should reset the idle clock (an
        automatic background poll should not)."""
        if not token:
            return None
        now = clock.to_db(clock.now())
        idle = timedelta(minutes=self.session_cfg["idle_minutes"])
        with self.sessions.begin() as session:
            row = session.get(Session, _hash(token))
            if (row is None or row.revoked_at is not None or now >= row.expires_at
                    or now - row.last_seen_at > idle):
                return None
            user = session.get(User, row.user_id)
            if user is None or not user.active:
                return None
            if real:
                row.last_seen_at = now
            return Identity(user.id, user.username, user.role, user.doctor_id, csrf_for(token))

    def logout(self, token: str) -> None:
        with self.sessions.begin() as session:
            row = session.get(Session, _hash(token))
            if row is not None and row.revoked_at is None:
                row.revoked_at = clock.to_db(clock.now())

    # ----- accounts ------------------------------------------------------------------------

    def list_users(self) -> list[dict]:
        with self.sessions() as session:
            return [_public(user) for user in session.scalars(select(User).order_by(User.id))]

    def create_user(self, actor_id: int | None, username: str, password: str, role: str,
                    doctor_id: str | None) -> dict:
        username = username.strip().lower()
        if not re.fullmatch(USERNAME, username):
            raise ActionRejected("usernames are 3 to 64 letters, digits, dots, dashes or "
                                 "underscores")
        self._check_password(password)
        with self._admin_guard, self.sessions.begin() as session:
            if session.scalar(select(User.id).where(User.username == username)) is not None:
                raise ActionRejected("that username is taken")
            self._check_role(session, role, doctor_id)
            user = User(username=username, password_hash=self._hasher.hash(password), role=role,
                        doctor_id=doctor_id, active=True, failed_logins=0,
                        created_at=clock.to_db(clock.now()))
            session.add(user)
            session.flush()
            self._audit(session, actor_id, "create_user", username,
                        {"role": role, "doctor_id": doctor_id})
            return _public(user)

    def update_user(self, actor_id: int, user_id: int, changes: dict) -> dict:
        """`changes`: any of password, role, doctor_id, active. A change of password, role,
        doctor or a deactivation ends the user's sessions."""
        with self._admin_guard, self.sessions.begin() as session:
            user = session.get(User, user_id, with_for_update=True)
            if user is None:
                raise ActionRejected("no such user")
            role = changes.get("role") or user.role
            doctor_id = changes["doctor_id"] if "doctor_id" in changes else (
                user.doctor_id if role == "Doctor" else None)
            active = user.active if changes.get("active") is None else changes["active"]
            self._check_role(session, role, doctor_id)
            if user.role == "Admin" and user.active and (role != "Admin" or not active):
                others = session.scalar(select(User.id).where(
                    User.role == "Admin", User.active, User.id != user.id).limit(1))
                if others is None:
                    raise ActionRejected("this is the last active admin, which cannot be "
                                         "deactivated or lose the admin role")
            password = changes.get("password")
            if password is not None:
                self._check_password(password)
                user.password_hash = self._hasher.hash(password)
                user.failed_logins, user.first_failed_at, user.locked_until = 0, None, None
            end = (password is not None or role != user.role or doctor_id != user.doctor_id
                   or (user.active and not active))
            details = {name: value for name, value in
                       (("role", role), ("doctor_id", doctor_id), ("active", active))
                       if value != getattr(user, name)}
            if password is not None:
                details["password_changed"] = True
            user.role, user.doctor_id, user.active = role, doctor_id, active
            if end:
                session.execute(update(Session).where(
                    Session.user_id == user.id, Session.revoked_at.is_(None))
                    .values(revoked_at=clock.to_db(clock.now())))
            self._audit(session, actor_id, "update_user", user.username, details)
            return _public(user)

    def _check_password(self, password: str) -> None:
        shortest = self.login_cfg["password_min_length"]
        if not shortest <= len(password) <= MAX_PASSWORD_LENGTH:
            raise ActionRejected(f"passwords are {shortest} to {MAX_PASSWORD_LENGTH} characters")

    @staticmethod
    def _check_role(session, role: str, doctor_id: str | None) -> None:
        if role not in ROLES:
            raise ActionRejected("unknown role")
        if role != "Doctor" and doctor_id is not None:
            raise ActionRejected("only a Doctor account is linked to a doctor")
        if role == "Doctor" and (doctor_id is None or session.get(Doctor, doctor_id) is None):
            raise ActionRejected("a Doctor account needs an existing doctor_id")

    @staticmethod
    def _audit(session, actor_id, action: str, target: str, details: dict) -> None:
        session.add(AdminAudit(at=clock.to_db(clock.now()), user_id=actor_id, action=action,
                               target=target, details=details))


def _public(user: User) -> dict:
    return {"id": user.id, "username": user.username, "role": user.role,
            "doctor_id": user.doctor_id, "active": user.active}
