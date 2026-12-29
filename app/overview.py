"""Collects everything the page shows."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import Course, Deadline, Lecture, SyncState, Todo, TodoChange

DAYS = 60


class Row(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LectureOut(Row):
    title: str
    kind: str | None
    room: str | None
    lecturer: str | None
    starts: datetime
    ends: datetime
    all_day: bool


class DeadlineOut(Row):
    title: str
    kind: str | None
    due: datetime
    all_day: bool
    url: str | None
    course: str | None = None
    days_left: int  # calendar days, 0 = today, negative = overdue
    overdue: bool


class TodoOut(Row):
    id: str
    title: str
    priority: str | None
    planned: datetime | None
    all_day: bool
    url: str | None
    course: str | None = None


class SourceOut(Row):
    source: str
    last_success: datetime | None
    error: str | None


class Overview(BaseModel):
    now: datetime
    timezone: str
    demo: bool
    lectures: list[LectureOut]
    deadlines: list[DeadlineOut]
    todos: list[TodoOut]
    sources: list[SourceOut]
    todo_error: str | None  # why a ticked to-do could not be saved in Notion


def is_overdue(deadline: Deadline, now: datetime, tz: ZoneInfo) -> bool:
    if deadline.all_day:  # the whole day still counts
        return deadline.due.astimezone(tz).date() < now.astimezone(tz).date()
    return deadline.due < now


def build(db: Session, now: datetime, tz: ZoneInfo, demo: bool) -> Overview:
    today = now.astimezone(tz).date()
    start = datetime.combine(today, time.min, tz)
    end = datetime.combine(today + timedelta(days=DAYS), time.min, tz)

    lectures = db.scalars(
        select(Lecture)
        .where(Lecture.ends > start, Lecture.starts < end)
        .order_by(Lecture.starts, Lecture.title)
    )
    deadlines = db.execute(
        select(Deadline, Course.name)
        .outerjoin(Course, Course.id == Deadline.course_id)
        .where(~Deadline.done)
        .order_by(Deadline.due, Deadline.title)
    )
    todos = db.execute(
        select(Todo, Course.name)
        .outerjoin(Course, Course.id == Todo.course_id)
        .outerjoin(TodoChange, TodoChange.todo_id == Todo.id)
        .where(~func.coalesce(TodoChange.done, Todo.done))
        .order_by(Todo.planned.nulls_last(), Todo.title)
    )
    return Overview(
        now=now,
        timezone=str(tz),
        demo=demo,
        lectures=[LectureOut.model_validate(row) for row in lectures],
        deadlines=[
            DeadlineOut(
                title=row.title,
                kind=row.kind,
                due=row.due,
                all_day=row.all_day,
                url=row.url,
                course=course,
                days_left=(row.due.astimezone(tz).date() - today).days,
                overdue=is_overdue(row, now, tz),
            )
            for row, course in deadlines
        ],
        todos=[
            TodoOut.model_validate(row).model_copy(update={"course": course})
            for row, course in todos
        ],
        sources=[
            SourceOut.model_validate(row)
            for row in db.scalars(select(SyncState).order_by(SyncState.source))
        ],
        todo_error=db.scalar(select(func.min(TodoChange.error))),
    )
