import os

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.orm import Session

TEST_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://study:study@127.0.0.1:55433/study_test"
)
# The tests truncate all tables, so never let them run against a regular database.
if not (make_url(TEST_URL).database or "").endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL must point to a database whose name ends in _test")
os.environ["DATABASE_URL"] = TEST_URL

from app.db import Base, get_engine  # noqa: E402


@pytest.fixture(scope="session")
def alembic_config():
    return Config("alembic.ini")


@pytest.fixture(scope="session")
def migrated(alembic_config):
    url = make_url(TEST_URL)
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()
    command.upgrade(alembic_config, "head")
    yield get_engine()
    get_engine().dispose()


@pytest.fixture
def engine(migrated):
    with migrated.begin() as conn:
        conn.execute(text("TRUNCATE " + ", ".join(Base.metadata.tables)))
    return migrated


@pytest.fixture
def db(engine):
    with Session(engine) as session:
        yield session
