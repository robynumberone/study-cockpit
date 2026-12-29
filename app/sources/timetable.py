"""Reads the timetable from an iCalendar feed."""

import re
from collections.abc import Iterable
from datetime import datetime, time
from zoneinfo import ZoneInfo

import httpx
import icalendar
import recurring_ical_events

from app.db import Lecture
from app.sources.errors import SourceError

# Course name (-123456) (Type of course (IL)), Lecturer, Group, ...
SUMMARY = re.compile(
    r"^(?P<title>.+?) \(-?\d+\) \((?:[^()]*\((?P<short>[^()]+)\)|(?P<kind>[^()]+))\)"
    r"(?:, (?P<lecturer>[^,]+))?"
)
ROOM = re.compile(r"\b\w+\.\w+\.\w+\b")
NO_ROOM = "Ohne Ort"  # what the university enters for events without a room

# Bachelor thesis and project work: whole days without a room are only reserved for working on them.
SELF_STUDY = {"BA", "PA"}


def download(url: str) -> str:
    response = httpx.get(
        re.sub(r"^webcals?://", "https://", url), timeout=30, follow_redirects=True
    )
    response.raise_for_status()
    return response.text


def _moment(value: datetime, tz: ZoneInfo) -> tuple[datetime, bool]:
    if not isinstance(value, datetime):
        return datetime.combine(value, time.min, tz), True
    return (value if value.tzinfo else value.replace(tzinfo=tz)), False


def parse_event(event: icalendar.Event, tz: ZoneInfo) -> Lecture:
    summary = " ".join(str(event.get("SUMMARY", "")).split())
    location = " ".join(str(event.get("LOCATION", "")).split()).strip(" .,")
    starts, all_day = _moment(event.start, tz)
    ends, _ = _moment(event.end, tz)
    match = SUMMARY.match(summary)
    room = ROOM.search(location)
    return Lecture(
        # Events in an unknown format are shown as they are.
        title=match["title"] if match else summary or "Untitled",
        kind=(match["short"] or match["kind"]) if match else None,
        lecturer=match["lecturer"] if match else None,
        room=room[0] if room else None if location == NO_ROOM else location or None,
        starts=starts,
        ends=ends,
        all_day=all_day,
    )


def parse(
    text: str, start: datetime, end: datetime, tz: ZoneInfo, hide: Iterable[str] = ()
) -> list[Lecture]:
    try:
        calendar = icalendar.Calendar.from_ical(text)
    except ValueError:
        raise SourceError("The timetable address did not return a calendar") from None
    events = recurring_ical_events.of(calendar).between(start, end)
    rows = [parse_event(e, tz) for e in events if e.get("STATUS") != "CANCELLED"]
    hidden = [part.casefold() for part in hide]
    return [
        row
        for row in rows
        if (row.room or row.kind not in SELF_STUDY)
        and not any(part in row.title.casefold() for part in hidden)
    ]
