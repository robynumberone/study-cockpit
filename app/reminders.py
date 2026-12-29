"""Sends reminders to the phone through ntfy. Test it with: python -m app.reminders"""

import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import Deadline, Lecture, SentReminder
from app.overview import is_overdue
from app.sources.errors import describe

log = logging.getLogger("reminders")

DAYS_BEFORE = (7, 1)
REMIND_AT = time(9, 0)
# The preview is skipped if the server was off all evening.
PREVIEW_FROM, PREVIEW_UNTIL = time(18, 0), time(22, 0)

# Prüfungstermin: <number> <semester> <hours> <type> <course> bei <lecturer>, ...
EXAM = re.compile(r"^Prüfungstermin: (?:\S+ ){4}(?P<course>.+?) bei ")


@dataclass(frozen=True)
class Message:
    key: str  # every key is sent only once
    title: str
    body: str


type Send = Callable[[Message], None]


def _short(title: str) -> str:
    match = EXAM.match(title)
    return f"Prüfung: {match['course']}" if match else title


def _in_days(days: int) -> str:
    return {0: "today", 1: "tomorrow"}.get(days, f"in {days} days")


def deadline_messages(rows: Iterable[Deadline], now: datetime, tz: ZoneInfo) -> list[Message]:
    today = now.astimezone(tz).date()
    result = []
    for row in rows:
        if row.done or is_overdue(row, now, tz):
            continue
        due = row.due.astimezone(tz)
        reached = [
            days
            for days in DAYS_BEFORE
            if now >= datetime.combine(due.date() - timedelta(days=days), REMIND_AT, tz)
        ]
        if not reached:
            continue
        # Only the latest step counts, so late entries don't cause several messages at once.
        # The due date is part of the key: moving a deadline starts over.
        key = f"deadline:{row.id}:{due.astimezone(UTC).isoformat()}:{min(reached)}"
        when = f"{due:%a %d %b}" if row.all_day else f"{due:%a %d %b, %H:%M}"
        body = f"{row.kind}, {when}" if row.kind else when
        result.append(Message(key, f"{row.title} {_in_days((due.date() - today).days)}", body))
    return result


def preview_message(
    lectures: Iterable[Lecture], deadlines: Iterable[Deadline], now: datetime, tz: ZoneInfo
) -> Message | None:
    local = now.astimezone(tz)
    if not PREVIEW_FROM <= local.time() < PREVIEW_UNTIL:
        return None
    tomorrow = local.date() + timedelta(days=1)
    entries: list[tuple[datetime, bool, str]] = [
        (row.starts, row.all_day, ", ".join(filter(None, (_short(row.title), row.room))))
        for row in lectures
    ] + [(row.due, row.all_day, f"Due: {row.title}") for row in deadlines if not row.done]
    lines = [
        text if all_day else f"{moment.astimezone(tz):%H:%M} {text}"
        for moment, all_day, text in sorted(entries, key=lambda e: (e[0], e[2]))
        if moment.astimezone(tz).date() == tomorrow
    ]
    if not lines:
        return None
    return Message(f"preview:{tomorrow}", f"Tomorrow, {tomorrow:%a %d %b}", "\n".join(lines))


def lecture_messages(
    rows: Iterable[Lecture], now: datetime, tz: ZoneInfo, before: timedelta
) -> list[Message]:
    # Grouped by start, because an exam in two rooms is listed twice.
    starting: dict[datetime, list[Lecture]] = {}
    for row in rows:
        if not row.all_day and row.starts - before <= now < row.starts:
            starting.setdefault(row.starts, []).append(row)
    result = []
    for starts, group in sorted(starting.items()):
        titles = " / ".join(dict.fromkeys(_short(row.title) for row in group))
        rooms = ", ".join(dict.fromkeys(row.room for row in group if row.room))
        key = f"lecture:{starts.astimezone(UTC).isoformat()}"
        title = f"{titles} at {starts.astimezone(tz):%H:%M}"
        result.append(Message(key, title, rooms or "No room given"))
    return result


def ntfy(settings: Settings) -> Send:
    topic = settings.ntfy_topic.get_secret_value()

    def send(message: Message) -> None:
        payload = {"topic": topic, "title": message.title, "message": message.body}
        httpx.post(settings.ntfy_url, json=payload, timeout=20).raise_for_status()

    return send


def send_due(
    engine: Engine, now: datetime, tz: ZoneInfo, send: Send, before_lecture: timedelta = timedelta()
) -> int:
    """Send everything that is due and not sent yet. Failed messages are retried next time."""
    sent = 0
    with Session(engine) as session:
        deadlines = session.scalars(select(Deadline).order_by(Deadline.due)).all()
        lectures = session.scalars(select(Lecture)).all()
        # Lectures first, they can't wait if sending fails halfway.
        messages = lecture_messages(lectures, now, tz, before_lecture)
        messages += deadline_messages(deadlines, now, tz)
        if preview := preview_message(lectures, deadlines, now, tz):
            messages.append(preview)
        for message in messages:
            if session.get(SentReminder, message.key):
                continue
            try:
                send(message)
            except httpx.HTTPError as exc:
                log.warning("Reminder not sent, will retry: %s", describe(exc))
                break
            session.add(SentReminder(key=message.key, sent_at=now))
            session.commit()
            sent += 1
    return sent


def main() -> None:
    settings = get_settings()
    if not settings.ntfy_topic:
        raise SystemExit("NTFY_TOPIC is not set")
    try:
        ntfy(settings)(Message("test", "Study Cockpit", "Reminders are working."))
    except httpx.HTTPError as exc:
        raise SystemExit(f"Test message not sent: {describe(exc)}") from None
    print("Test message sent")


if __name__ == "__main__":
    main()
