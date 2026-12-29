from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from app import reminders
from app.config import Settings
from app.db import Deadline, Lecture

TZ = ZoneInfo("Europe/Vienna")
DUE = datetime(2027, 1, 18, 9, 35, tzinfo=TZ)


def deadline(due: datetime = DUE, **values) -> Deadline:
    defaults = {"id": "d1", "title": "Quiz", "kind": "Exam", "all_day": False, "done": False}
    return Deadline(due=due, **{**defaults, **values})


def lecture(starts: datetime, title: str = "Statistics") -> Lecture:
    ends = starts + timedelta(hours=1)
    return Lecture(title=title, room="A1.EG.001", starts=starts, ends=ends, all_day=False)


@pytest.mark.parametrize(
    ("now", "title"),
    [
        (datetime(2027, 1, 11, 8, 59), None),
        (datetime(2027, 1, 11, 9, 0), "Quiz in 7 days"),
        (datetime(2027, 1, 14, 20, 0), "Quiz in 4 days"),  # entered late
        (datetime(2027, 1, 17, 9, 0), "Quiz tomorrow"),
        (datetime(2027, 1, 18, 9, 0), "Quiz today"),
        (datetime(2027, 1, 18, 9, 36), None),
    ],
)
def test_deadline_steps(now, title):
    messages = reminders.deadline_messages([deadline()], now.replace(tzinfo=TZ), TZ)
    assert [m.title for m in messages] == ([title] if title else [])


def test_done_deadline_is_silent():
    assert not reminders.deadline_messages([deadline(done=True)], DUE - timedelta(days=1), TZ)


def test_preview_lists_tomorrow_in_order():
    evening = datetime(2027, 1, 17, 18, 0, tzinfo=TZ)
    message = reminders.preview_message(
        [lecture(DUE.replace(hour=14, minute=0)), lecture(evening, "Today")],
        [deadline(), deadline(datetime(2027, 1, 18, tzinfo=TZ), title="Essay", all_day=True)],
        evening,
        TZ,
    )
    assert message.title == "Tomorrow, Mon 18 Jan"
    assert message.body == "Due: Essay\n09:35 Due: Quiz\n14:00 Statistics, A1.EG.001"


def test_preview_only_in_the_evening_and_only_if_needed():
    rows = [lecture(DUE)]
    noon = datetime(2027, 1, 17, 12, tzinfo=TZ)
    assert reminders.preview_message(rows, [], noon, TZ) is None
    assert reminders.preview_message([], [], noon.replace(hour=19), TZ) is None


def test_every_message_is_sent_once_and_retried_after_failure(engine, db):
    db.add(deadline())
    db.commit()
    now = DUE - timedelta(days=1)
    outbox = []

    def broken(_):
        raise httpx.ConnectError("offline")

    assert reminders.send_due(engine, now, TZ, broken) == 0
    assert reminders.send_due(engine, now, TZ, outbox.append) == 1
    assert reminders.send_due(engine, now, TZ, outbox.append) == 0

    db.get(Deadline, "d1").due = DUE + timedelta(hours=2)
    db.commit()
    assert reminders.send_due(engine, now, TZ, outbox.append) == 1
    assert len(outbox) == 2


def test_ntfy_request(monkeypatch):
    calls = []

    def post(url, **kwargs):
        calls.append((url, kwargs["json"]))
        return httpx.Response(200, request=httpx.Request("POST", url))

    monkeypatch.setattr(reminders.httpx, "post", post)
    settings = Settings(database_url="unused", ntfy_topic="topic")
    reminders.ntfy(settings)(reminders.Message("k", "Prüfung", "Text"))
    assert calls == [("https://ntfy.sh", {"topic": "topic", "title": "Prüfung", "message": "Text"})]


@pytest.mark.parametrize(("minutes", "expected"), [(46, 0), (45, 1), (1, 1), (0, 0)])
def test_lecture_reminder_window(minutes, expected):
    now = DUE - timedelta(minutes=minutes)
    messages = reminders.lecture_messages([lecture(DUE)], now, TZ, timedelta(minutes=45))
    assert len(messages) == expected


def test_same_start_is_one_message():
    rows = [lecture(DUE), lecture(DUE), lecture(DUE + timedelta(hours=3))]
    rows[1].room = "A1.EG.002"
    for row in rows[:2]:
        row.title = f"Prüfungstermin: A1.0000001 26W 3SSt IL Web Design 2 bei Ada, -, {row.room}"
    [message] = reminders.lecture_messages(rows, DUE - timedelta(minutes=5), TZ, timedelta(hours=1))
    assert message.title == "Prüfung: Web Design 2 at 09:35"
    assert message.body == "A1.EG.001, A1.EG.002"


def test_lecture_reminder_is_sent_once_and_can_be_off(engine, db):
    db.add(lecture(DUE))
    db.commit()
    now, outbox = DUE - timedelta(minutes=30), []
    assert reminders.send_due(engine, now, TZ, outbox.append) == 0
    for expected in (1, 0):
        sent = reminders.send_due(engine, now, TZ, outbox.append, timedelta(minutes=45))
        assert sent == expected
