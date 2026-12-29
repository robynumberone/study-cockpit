from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from app.sources import notion
from app.sources.errors import SourceError

TZ = ZoneInfo("Europe/Vienna")


def page(**properties) -> dict:
    return {"id": "page-1", "url": "https://app.notion.com/p/page-1", "properties": properties}


def title(value: str) -> dict:
    return {"type": "title", "title": [{"plain_text": value}] if value else []}


def deadline(start: str | None, status: str = "Offen") -> dict:
    return page(
        Titel=title("Quiz 1"),
        Typ={"type": "select", "select": {"name": "🧪 Prüfung"}},
        Status={"type": "status", "status": {"name": status}},
        Kurs={"type": "relation", "relation": [{"id": "course-1"}]},
        **{"Fällig": {"type": "date", "date": {"start": start, "end": None} if start else None}},
    )


def test_deadline_with_time():
    row = notion.parse_deadline(deadline("2027-01-11T08:15:00.000+01:00"), TZ)
    assert row.due == datetime(2027, 1, 11, 8, 15, tzinfo=TZ)
    assert (row.title, row.kind, row.all_day, row.done) == ("Quiz 1", "Exam", False, False)
    assert row.course_id == "course-1"


def test_deadline_without_time_starts_at_local_midnight():
    row = notion.parse_deadline(deadline("2027-07-01", status="Erledigt"), TZ)
    assert row.due == datetime(2027, 7, 1, tzinfo=TZ)
    assert row.all_day and row.done


def test_deadline_without_date_is_skipped():
    assert notion.parse_deadline(deadline(None), TZ) is None


def test_todo_with_empty_fields():
    row = notion.parse_todo(
        page(
            Aufgabe=title(""),
            Erledigt={"type": "checkbox", "checkbox": False},
            Kurs={"type": "relation", "relation": []},
            **{
                "Priorität": {"type": "select", "select": None},
                "Geplant für": {"type": "date", "date": None},
            },
        ),
        TZ,
    )
    assert (row.title, row.priority, row.planned, row.course_id) == ("Untitled", None, None, None)


def test_unknown_label_is_kept():
    row = deadline("2027-01-11")
    row["properties"]["Typ"]["select"]["name"] = "Exkursion"
    assert notion.parse_deadline(row, TZ).kind == "Exkursion"


def test_renamed_property_is_reported():
    with pytest.raises(SourceError, match="Semester"):
        notion.parse_course(page(Kurs=title("Statistics")))


def test_client_follows_pages_and_waits_on_rate_limit(monkeypatch):
    waits = []
    monkeypatch.setattr(notion.time, "sleep", waits.append)
    answers = iter(
        [
            httpx.Response(200, json={"results": [1], "has_more": True, "next_cursor": "c"}),
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json={"results": [2], "has_more": False}),
        ]
    )
    bodies = []

    def handler(request):
        bodies.append(request.content)
        return next(answers)

    client = notion.NotionClient("token", httpx.MockTransport(handler))
    assert list(client.pages("source")) == [1, 2]
    assert waits == [2]
    assert b'"start_cursor"' not in bodies[0] and b'"start_cursor"' in bodies[2]
