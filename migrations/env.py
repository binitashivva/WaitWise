"""Alembic environment: uses the URL passed by the caller, else DB_NAME from .env."""

from alembic import context
from sqlalchemy import create_engine

from src.backend.models import Base
from src.backend.settings import database_url

url = context.config.attributes.get("url") or database_url()
engine = create_engine(url)
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
