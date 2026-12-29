from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app import overview, sync
from app.config import Settings
from app.db import Course, Deadline, Lecture, Todo, TodoChange
from app.main import app

TZ = ZoneInfo("Europe/Vienna")
NOW = datetime(2027, 1, 11, 9, 0, tzinfo=TZ)


def deadline(id_: str, due: datetime, **values) -> Deadline:
    defaults = {"title": id_, "all_day": False, "done": False}
    return Deadline(id=id_, due=due, **{**defaults, **values})


def lecture(title: str, starts: datetime, ends: datetime) -> Lecture:
    return Lecture(title=title, starts=starts, ends=ends, all_day=False)


def build(db, *rows) -> overview.Overview:
    db.add_all(rows)
    db.flush()
    return overview.build(db, NOW, TZ, demo=False)


def test_deadlines_count_calendar_days(db):
    result = build(
        db,
        Course(id="c1", name="Statistics"),
        deadline("tomorrow early", datetime(2027, 1, 12, 0, 30, tzinfo=TZ), course_id="c1"),
        deadline("whole day", datetime(2027, 1, 11, tzinfo=TZ), all_day=True),
        deadline("this morning", datetime(2027, 1, 11, 8, 0, tzinfo=TZ)),
        deadline("done", datetime(2027, 1, 13, tzinfo=TZ), done=True),
        deadline("long ago", datetime(2026, 12, 1, tzinfo=TZ)),
    )
    assert [(d.title, d.days_left, d.overdue, d.course) for d in result.deadlines] == [
        ("long ago", -41, True, None),
        ("whole day", 0, False, None),
        ("this morning", 0, True, None),
        ("tomorrow early", 1, False, "Statistics"),
    ]


def test_timetable_starts_today_and_covers_60_days(db):
    def at(day, hour):
        return datetime(2027, 1, day, hour, tzinfo=TZ)

    result = build(
        db,
        lecture("yesterday", at(10, 8), at(10, 10)),
        lecture("earlier today", at(11, 7), at(11, 8)),
        lecture("last day", at(11, 8) + timedelta(days=59), at(11, 10) + timedelta(days=59)),
        lecture("too late", at(11, 0) + timedelta(days=60), at(11, 10) + timedelta(days=60)),
    )
    assert [row.title for row in result.lectures] == ["earlier today", "last day"]


def test_todos_without_date_come_last(db):
    todos = [
        Todo(id="1", title="someday", all_day=False, done=False),
        Todo(id="2", title="planned", planned=NOW, all_day=False, done=False),
        Todo(id="3", title="done", all_day=False, done=True),
    ]
    assert [t.title for t in build(db, *todos).todos] == ["planned", "someday"]


@pytest.fixture
def client(engine):
    return TestClient(app, base_url="http://localhost")


def test_api_and_page(engine, client):
    sync.sync_all(engine, Settings(database_url="unused", demo=True), datetime.now(TZ))
    body = client.get("/api/overview").json()
    assert body["lectures"] and body["deadlines"] and body["todos"]
    assert {s["source"] for s in body["sources"]} == set(sync.TABLES)
    assert "Study Cockpit" in client.get("/").text
    assert client.get("/healthz").json()["status"] == "ok"


def test_unknown_host_is_refused(client):
    assert client.get("/api/overview", headers={"Host": "evil.example"}).status_code == 400


def test_ticked_todo_disappears_even_if_a_sync_brings_it_back(engine, db, client):
    def rows():
        return [Todo(id="t1", title="Read", all_day=False, done=False)]

    sync.sync_source(engine, "todos", rows, NOW)
    assert client.put("/api/todos/t1", json={"done": True}).status_code == 204
    sync.sync_source(engine, "todos", rows, NOW)
    assert client.get("/api/overview").json()["todos"] == []

    client.put("/api/todos/t1", json={"done": False})
    assert [t["id"] for t in client.get("/api/overview").json()["todos"]] == ["t1"]
    assert db.get(TodoChange, "t1").done is False


def test_unknown_todo(client):
    assert client.put("/api/todos/nope", json={"done": True}).status_code == 404
