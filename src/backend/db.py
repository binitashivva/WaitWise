"""Engine, migrations and the lock that keeps a single server process per database."""

from __future__ import annotations

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from src.backend.settings import ROOT

LOCK_KEY = 0x57414954          # "WAIT"; any fixed number below 2**31


def make_engine(url: URL):
    # hide_parameters keeps values (hashes among them) out of logged database errors.
    return create_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=30,
                         hide_parameters=True)


def make_sessions(engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)


def alembic_config(url: URL) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.attributes["url"] = url
    return config


def migrate(url: URL, revision: str = "head") -> None:
    command.upgrade(alembic_config(url), revision)


class ServerLock:
    """A PostgreSQL advisory lock held on its own connection for as long as the server runs."""

    def __init__(self, engine):
        self._engine = engine
        self._connection = None
        self.pid: int | None = None

    def acquire(self) -> bool:
        connection = self._engine.connect().execution_options(isolation_level="AUTOCOMMIT")
        if not connection.scalar(text("select pg_try_advisory_lock(:key)"), {"key": LOCK_KEY}):
            connection.close()
            return False
        self._connection = connection
        self.pid = connection.scalar(text("select pg_backend_pid()"))
        return True

    def alive(self) -> bool:
        if self._connection is None:
            return False
        try:
            self._connection.execute(text("select 1"))
            return True
        except Exception:                      # any failure means we cannot rely on the lock
            return False

    def held_in(self, session: Session) -> bool:
        """Checked inside every write transaction: does our connection still hold the lock?"""
        return session.execute(text(
            "select 1 from pg_locks where locktype = 'advisory' and granted and classid = 0 "
            "and objid = :key and pid = :pid and database = "
            "(select oid from pg_database where datname = current_database())"),
            {"key": LOCK_KEY, "pid": self.pid}).first() is not None

    def release(self) -> None:
        connection, self._connection, self.pid = self._connection, None, None
        if connection is None:
            return
        try:
            connection.execute(text("select pg_advisory_unlock(:key)"), {"key": LOCK_KEY})
            connection.close()
        except Exception:
            connection.invalidate()
