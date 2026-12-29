"""Reads courses, deadlines and to-dos from Notion and ticks off to-dos.

The property names match my databases.
"""

import time
from collections.abc import Iterator
from datetime import date, datetime
from datetime import time as clock
from zoneinfo import ZoneInfo

import httpx

from app.db import Course, Deadline, Todo
from app.sources.errors import SourceError

API = "https://api.notion.com/v1"
API_VERSION = "2025-09-03"
ATTEMPTS = 3

# The page is in English, my databases are in German. Unknown labels stay as they are.
LABELS = {
    "Abgabe": "Assignment",
    "Prüfung": "Exam",
    "Präsentation": "Presentation",
    "Projekt": "Project",
    "Hoch": "High",
    "Mittel": "Medium",
    "Niedrig": "Low",
}


class NotionClient:
    def __init__(self, token: str, transport: httpx.BaseTransport | None = None) -> None:
        self._http = httpx.Client(
            headers={"Authorization": f"Bearer {token}", "Notion-Version": API_VERSION},
            timeout=20,
            transport=transport,
        )

    def pages(self, data_source_id: str) -> Iterator[dict]:
        body: dict = {"page_size": 100}
        while True:
            url = f"{API}/data_sources/{data_source_id}/query"
            result = self._request("POST", url, body)
            yield from result["results"]
            if not result.get("has_more"):
                return
            body["start_cursor"] = result["next_cursor"]

    def set_todo_done(self, page_id: str, done: bool) -> None:
        body = {"properties": {"Erledigt": {"checkbox": done}}}
        self._request("PATCH", f"{API}/pages/{page_id}", body)

    def _request(self, method: str, url: str, body: dict) -> dict:
        for attempt in range(1, ATTEMPTS + 1):
            response = self._http.request(method, url, json=body)
            if response.status_code != 429 or attempt == ATTEMPTS:
                break
            time.sleep(min(float(response.headers.get("Retry-After", 1)), 30))
        response.raise_for_status()
        return response.json()


def _property(page: dict, name: str) -> dict:
    try:
        return page["properties"][name]
    except KeyError:
        raise SourceError(f"Property '{name}' not found in Notion") from None


def _text(page: dict, name: str) -> str | None:
    prop = _property(page, name)
    return "".join(part["plain_text"] for part in prop[prop["type"]]).strip() or None


def _option(page: dict, name: str) -> str | None:
    """Name of a select or status option, without the emoji in front of it."""
    prop = _property(page, name)
    option = prop[prop["type"]]
    if not option:
        return None
    label = option["name"]
    first, _, rest = label.partition(" ")
    return rest if rest and not any(c.isalnum() for c in first) else label


def _label(page: dict, name: str) -> str | None:
    option = _option(page, name)
    return LABELS.get(option, option) if option else None


def _relation(page: dict, name: str) -> str | None:
    related = _property(page, name)["relation"]
    return related[0]["id"] if related else None


def _date(page: dict, name: str, tz: ZoneInfo) -> tuple[datetime | None, bool]:
    """Start of a date property and whether it has no time of day."""
    value = _property(page, name)["date"]
    if not value:
        return None, False
    start = value["start"]
    if len(start) == len("2026-01-31"):
        return datetime.combine(date.fromisoformat(start), clock.min, tz), True
    moment = datetime.fromisoformat(start)
    return (moment if moment.tzinfo else moment.replace(tzinfo=tz)), False


def parse_course(page: dict) -> Course:
    return Course(
        id=page["id"],
        name=_text(page, "Kurs") or "Untitled",
        semester=_text(page, "Semester"),
        status=_option(page, "Status"),
    )


def parse_deadline(page: dict, tz: ZoneInfo) -> Deadline | None:
    due, all_day = _date(page, "Fällig", tz)
    if due is None:
        return None
    return Deadline(
        id=page["id"],
        title=_text(page, "Titel") or "Untitled",
        kind=_label(page, "Typ"),
        due=due,
        all_day=all_day,
        done=_option(page, "Status") == "Erledigt",
        course_id=_relation(page, "Kurs"),
        url=page.get("url"),
    )


def parse_todo(page: dict, tz: ZoneInfo) -> Todo:
    planned, all_day = _date(page, "Geplant für", tz)
    return Todo(
        id=page["id"],
        title=_text(page, "Aufgabe") or "Untitled",
        priority=_label(page, "Priorität"),
        planned=planned,
        all_day=all_day,
        done=_property(page, "Erledigt")["checkbox"],
        course_id=_relation(page, "Kurs"),
        url=page.get("url"),
    )
