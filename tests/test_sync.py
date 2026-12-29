from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic import command
from sqlalchemy import select

from app import sync
from app.config import Settings
from app.db import Course, Deadline, Lecture, SyncState, Todo

NOW = datetime(2027, 1, 11, 9, tzinfo=UTC)
SECRET = "https://example.org/calendar/secret-key.ics"


def settings(**values) -> Settings:
    return Settings(database_url="unused", **values)


def course(name: str) -> Course:
    return Course(id="c1", name=name)


def test_demo_fills_everything_and_can_run_again(engine, db):
    for hours in (0, 1):
        sync.sync_all(engine, settings(demo=True), NOW + timedelta(hours=hours))
    for table in (Course, Deadline, Todo, Lecture):
        assert db.scalars(select(table)).first() is not None
    assert {s.source for s in db.scalars(select(SyncState))} == set(sync.TABLES)


def test_sync_replaces_old_rows(engine, db):
    sync.sync_source(engine, "courses", lambda: [course("Old")], NOW)
    sync.sync_source(engine, "courses", lambda: [course("New")], NOW)
    assert [c.name for c in db.scalars(select(Course))] == ["New"]


def test_failure_keeps_rows_and_hides_address(engine, db, caplog):
    sync.sync_source(engine, "courses", lambda: [course("Kept")], NOW)

    def fail():
        httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(403))).get(
            SECRET
        ).raise_for_status()

    later = NOW + timedelta(minutes=5)
    assert sync.sync_source(engine, "courses", fail, later) is False

    state = db.get(SyncState, "courses")
    assert (state.last_success, state.last_attempt, state.error) == (NOW, later, "HTTP 403")
    assert [c.name for c in db.scalars(select(Course))] == ["Kept"]
    assert "secret-key" not in caplog.text


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({}, set()),
        ({"calendar_url": SECRET}, {"timetable"}),
        ({"notion_deadlines_id": "x"}, set()),  # no token
        ({"notion_token": "t", "notion_deadlines_id": "x"}, {"deadlines"}),
    ],
)
def test_only_configured_sources_run(values, expected):
    assert set(sync.loaders(settings(**values), NOW)) == expected


def test_empty_variables_count_as_unset(monkeypatch):
    monkeypatch.setenv("CALENDAR_URL", "")
    assert settings().calendar_url is None


def test_models_match_migrations(migrated, alembic_config):
    command.check(alembic_config)
