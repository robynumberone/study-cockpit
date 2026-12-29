"""Copies all sources into the database. Run as a separate process: python -m app.sync"""

import logging
import signal
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import Engine, delete
from sqlalchemy.orm import Session

from app import reminders
from app.config import Settings, get_settings
from app.db import Base, Course, Deadline, Lecture, SyncState, Todo, get_engine
from app.sources import demo, notion, timetable
from app.sources.errors import describe

log = logging.getLogger("sync")

TABLES: dict[str, type[Base]] = {
    "courses": Course,
    "deadlines": Deadline,
    "todos": Todo,
    "timetable": Lecture,
}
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
            timetable.download(url), now - TIMETABLE_PAST, now + TIMETABLE_FUTURE, tz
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


def sync_all(engine: Engine, settings: Settings, now: datetime) -> None:
    for name, load in loaders(settings, now).items():
        sync_source(engine, name, load, now)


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
    while True:
        try:
            sync_all(get_engine(), settings, datetime.now(UTC))
            # Demo deadlines move along every day and would cause new messages all the time.
            if settings.ntfy_topic and not settings.demo:
                reminders.send_due(
                    get_engine(), datetime.now(UTC), settings.timezone, reminders.ntfy(settings)
                )
        except Exception as exc:
            log.error("Sync failed, will retry: %s", describe(exc))
        if stop.wait(settings.sync_interval_seconds):
            return


if __name__ == "__main__":
    main()
