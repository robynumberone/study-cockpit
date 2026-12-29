from collections.abc import Iterator
from datetime import datetime
from functools import lru_cache

from sqlalchemy import DateTime, Engine, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.config import get_settings


class Base(DeclarativeBase):
    type_annotation_map = {datetime: DateTime(timezone=True)}


class Course(Base):
    __tablename__ = "courses"

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    semester: Mapped[str | None]
    status: Mapped[str | None]


class Deadline(Base):
    __tablename__ = "deadlines"

    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    kind: Mapped[str | None]
    due: Mapped[datetime]  # local midnight if all_day is set
    all_day: Mapped[bool]
    done: Mapped[bool]
    # No foreign key: courses are synced separately and may briefly be missing.
    course_id: Mapped[str | None]
    url: Mapped[str | None]


class Todo(Base):
    __tablename__ = "todos"

    id: Mapped[str] = mapped_column(primary_key=True)
    title: Mapped[str]
    priority: Mapped[str | None]
    planned: Mapped[datetime | None]
    all_day: Mapped[bool]
    done: Mapped[bool]
    course_id: Mapped[str | None]
    url: Mapped[str | None]


class TodoChange(Base):
    """A to-do ticked on the page that still has to be saved in Notion.

    It overrides the synced value, so a sync in between can't undo it.
    """

    __tablename__ = "todo_changes"

    todo_id: Mapped[str] = mapped_column(primary_key=True)
    done: Mapped[bool]
    changed_at: Mapped[datetime]
    error: Mapped[str | None]


class Lecture(Base):
    __tablename__ = "lectures"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str]
    kind: Mapped[str | None]
    room: Mapped[str | None]
    lecturer: Mapped[str | None]
    starts: Mapped[datetime] = mapped_column(index=True)
    ends: Mapped[datetime]
    all_day: Mapped[bool]


class SyncState(Base):
    __tablename__ = "sync_state"

    source: Mapped[str] = mapped_column(primary_key=True)
    last_attempt: Mapped[datetime]
    last_success: Mapped[datetime | None]
    error: Mapped[str | None]


class SentReminder(Base):
    __tablename__ = "sent_reminders"

    key: Mapped[str] = mapped_column(primary_key=True)
    sent_at: Mapped[datetime]


@lru_cache
def get_engine() -> Engine:
    return create_engine(get_settings().database_url, pool_pre_ping=True)


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session
