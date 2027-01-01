"""Copies all sources into the database. Run as a separate process: python -m app.sync"""

import logging
import signal
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import Engine, delete, select, update
from sqlalchemy.orm import Session

from app import reminders
from app.config import Settings, get_settings
from app.db import Base, Course, Deadline, Lecture, SyncState, Todo, TodoChange, get_engine
from app.sources import demo, notion, timetable
from app.sources.errors import describe

log = logging.getLogger("sync")

TABLES: dict[str, type[Base]] = {
    "courses": Course,
    "deadlines": Deadline,
    "todos": Todo,
    "timetable": Lecture,
}
CHANGES_INTERVAL = 2  # seconds until a ticked to-do is sent to Notion
CHANGES_RETRY = 60
TIMETABLE_INTERVAL = 3600  # it rarely changes, so don't bother the university more often
TIMETABLE_PAST = timedelta(days=1)
TIMETABLE_FUTURE = timedelta(days=60)

type Loader = Callable[[], list[Base]]


def loaders(settings: Settings, now: datetime) -> dict[str, Loader]:
    """One function per configured source. Sources without settings are left out."""
    tz = settings.timezone
    if settings.demo:
        rows = demo.rows(now, tz)
        return {name: lambda name=name: rows[name] for name in TABLES}

    result: dict[str, Loader] = {}
    if settings.notion_token:
        client = notion.NotionClient(settings.notion_token.get_secret_value())
        if id_ := settings.notion_courses_id:
            result["courses"] = lambda id_=id_: [notion.parse_course(p) for p in client.pages(id_)]
        if id_ := settings.notion_deadlines_id:
            result["deadlines"] = lambda id_=id_: [
                row for p in client.pages(id_) if (row := notion.parse_deadline(p, tz))
            ]
        if id_ := settings.notion_todos_id:
            result["todos"] = lambda id_=id_: [notion.parse_todo(p, tz) for p in client.pages(id_)]
    if settings.calendar_url:
        url = settings.calendar_url.get_secret_value()
        result["timetable"] = lambda: timetable.parse(
            timetable.download(url),
            now - TIMETABLE_PAST,
            now + TIMETABLE_FUTURE,
            tz,
            hide=[text.strip() for text in settings.timetable_hide.split(",") if text.strip()],
        )
    return result


def sync_source(engine: Engine, name: str, load: Loader, now: datetime) -> bool:
    """Replace the stored rows of one source. If loading fails, the old rows stay."""
    error = None
    try:
        rows = load()
    except Exception as exc:  # one broken source must not stop the others
        error = describe(exc)
        log.warning("%s: %s", name, error)

    with Session(engine) as session, session.begin():
        state = session.get(SyncState, name) or SyncState(source=name)
        state.last_attempt = now
        state.error = error
        if error is None:
            state.last_success = now
            session.execute(delete(TABLES[name]))
            session.add_all(rows)
        session.add(state)
    return error is None


def sync_all(
    engine: Engine, settings: Settings, now: datetime, with_timetable: bool = True
) -> None:
    configured = loaders(settings, now)
    with Session(engine) as session, session.begin():
        # Otherwise demo data would stay on the page next to real data.
        for name in TABLES.keys() - configured.keys():
            session.execute(delete(TABLES[name]))
            session.execute(delete(SyncState).where(SyncState.source == name))
    for name, load in configured.items():
        if name == "timetable" and not with_timetable:
            continue
        sync_source(engine, name, load, now)


def push_changes(engine: Engine, client: notion.NotionClient) -> bool:
    """Save ticked to-dos in Notion. Returns False if something has to be retried."""
    complete = True
    with Session(engine) as session:
        for change in session.scalars(select(TodoChange)).all():
            todo_id, done, changed_at = change.todo_id, change.done, change.changed_at
            session.commit()  # don't keep a transaction open while waiting for Notion
            # The timestamp makes sure that a newer click in the meantime is not lost.
            same = (TodoChange.todo_id == todo_id, TodoChange.changed_at == changed_at)
            try:
                client.set_todo_done(todo_id, done)
            except httpx.HTTPError as exc:
                log.warning("To-do not saved in Notion: %s", describe(exc))
                response = getattr(exc, "response", None)
                if response is not None and response.status_code in (400, 404):
                    session.execute(delete(TodoChange).where(*same))  # deleted in Notion
                else:
                    session.execute(update(TodoChange).where(*same).values(error=describe(exc)))
                    complete = False
            else:
                session.execute(update(Todo).where(Todo.id == todo_id).values(done=done))
                session.execute(delete(TodoChange).where(*same))
            session.commit()
    return complete


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # httpx logs every address at INFO level, including the secret calendar URL.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    settings = get_settings()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())

    names = ", ".join(loaders(settings, datetime.now(UTC))) or "nothing configured"
    log.info("Syncing every %g seconds: %s", settings.sync_interval_seconds, names)
    # In demo mode ticked to-dos just stay in the database.
    client = None
    if settings.notion_token and not settings.demo:
        client = notion.NotionClient(settings.notion_token.get_secret_value())
    next_sync = next_push = next_timetable = time.monotonic()
    while True:
        try:
            if client and time.monotonic() >= next_push:
                complete = push_changes(get_engine(), client)
                next_push = time.monotonic() + (0 if complete else CHANGES_RETRY)
            if time.monotonic() >= next_sync:
                next_sync = time.monotonic() + settings.sync_interval_seconds
                with_timetable = time.monotonic() >= next_timetable
                if with_timetable:
                    next_timetable = time.monotonic() + TIMETABLE_INTERVAL
                sync_all(get_engine(), settings, datetime.now(UTC), with_timetable)
                # Demo deadlines move along every day and would cause new messages all the time.
                if settings.ntfy_topic and not settings.demo:
                    reminders.send_due(
                        get_engine(),
                        datetime.now(UTC),
                        settings.timezone,
                        reminders.ntfy(settings),
                        timedelta(minutes=settings.lecture_reminder_minutes),
                    )
        except Exception as exc:
            log.error("Sync failed, will retry: %s", describe(exc))
        if stop.wait(CHANGES_INTERVAL):
            return


if __name__ == "__main__":
    main()
