import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic import command
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import sync
from app.config import Settings
from app.db import Course, Deadline, Lecture, SyncState, Todo, TodoChange
from app.sources.notion import NotionClient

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


def test_timetable_can_be_left_out_and_keeps_its_rows(engine, db):
    sync.sync_all(engine, settings(demo=True), NOW)
    later = NOW + timedelta(minutes=5)
    sync.sync_all(engine, settings(demo=True), later, with_timetable=False)
    assert db.get(SyncState, "timetable").last_success == NOW
    assert db.get(SyncState, "deadlines").last_success == later
    assert db.scalars(select(Lecture)).first()


def test_data_of_unconfigured_sources_is_removed(engine, db):
    sync.sync_all(engine, settings(demo=True), NOW)
    sync.sync_all(engine, settings(), NOW)
    assert db.scalars(select(Lecture)).first() is None
    assert db.scalars(select(SyncState)).first() is None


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


def ticked(db) -> None:
    db.add(Todo(id="t1", title="Read", all_day=False, done=False))
    db.add(TodoChange(todo_id="t1", done=True, changed_at=NOW))
    db.commit()


def test_ticked_todo_is_saved_in_notion(engine, db):
    ticked(db)
    requests = []

    def handler(request):
        requests.append((request.method, request.url.path, request.content))
        return httpx.Response(200, json={})

    assert sync.push_changes(engine, NotionClient("t", httpx.MockTransport(handler)))
    [(method, path, body)] = requests
    assert (method, path) == ("PATCH", "/v1/pages/t1")
    assert json.loads(body) == {"properties": {"Erledigt": {"checkbox": True}}}
    db.expire_all()
    assert db.get(Todo, "t1").done and db.get(TodoChange, "t1") is None


@pytest.mark.parametrize(("status", "kept"), [(403, True), (503, True), (404, False)])
def test_change_is_kept_unless_todo_is_gone(engine, db, status, kept):
    ticked(db)
    client = NotionClient("t", httpx.MockTransport(lambda _: httpx.Response(status)))
    assert sync.push_changes(engine, client) is not kept
    db.expire_all()
    change = db.get(TodoChange, "t1")
    assert (change.error if change else None) == (f"HTTP {status}" if kept else None)


def test_newer_click_is_not_lost(engine, db):
    ticked(db)

    def handler(_):
        with Session(engine) as other:
            other.merge(TodoChange(todo_id="t1", done=False, changed_at=NOW + timedelta(seconds=1)))
            other.commit()
        return httpx.Response(200, json={})

    sync.push_changes(engine, NotionClient("t", httpx.MockTransport(handler)))
    db.expire_all()
    assert db.get(TodoChange, "t1").done is False


def test_hidden_courses_are_read_from_the_settings(monkeypatch):
    seen = []
    monkeypatch.setattr(sync.timetable, "download", lambda _: "")
    monkeypatch.setattr(sync.timetable, "parse", lambda *_, hide: seen.extend(hide) or [])
    values = settings(calendar_url="https://example.org", timetable_hide="Course A, Course B,")
    sync.loaders(values, NOW)["timetable"]()
    assert seen == ["Course A", "Course B"]
