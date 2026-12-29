"""Invented data for trying out the app without any accounts."""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from app.db import Base, Course, Deadline, Lecture, Todo

COURSES = {"web": "Web Development", "db": "Database Systems", "stat": "Statistics"}
# weekday, start, minutes, course, kind, room, lecturer
WEEK = [
    (0, time(8, 15), 150, "web", "IL", "A1.02.114", "Example Ada"),
    (0, time(13, 0), 90, "stat", "VO", "A1.EG.001", "Sample Max"),
    (1, time(9, 45), 135, "db", "IL", "B2.01.210", "Placeholder Kim"),
    (2, time(8, 15), 90, "stat", "UE", "A1.EG.003", "Sample Max"),
    (3, time(14, 45), 150, "web", "UE", "A1.02.114", "Example Ada"),
    (4, time(9, 0), 180, "db", "UE", "B2.01.212", "Placeholder Kim"),
]


def rows(now: datetime, tz: ZoneInfo) -> dict[str, list[Base]]:
    today = datetime.combine(now.astimezone(tz).date(), time.min)

    def at(days: int, clock: time = time.min) -> datetime:
        return datetime.combine(today + timedelta(days=days), clock, tz)

    lectures = []
    for offset in range(-1, 21):
        for weekday, start, minutes, course, kind, room, lecturer in WEEK:
            starts = at(offset, start)
            if starts.weekday() == weekday:
                lectures.append(
                    Lecture(
                        title=COURSES[course],
                        kind=kind,
                        room=room,
                        lecturer=lecturer,
                        starts=starts,
                        ends=starts + timedelta(minutes=minutes),
                        all_day=False,
                    )
                )

    def deadline(id_: str, title: str, kind: str, due: datetime, course: str, **extra) -> Deadline:
        values = {"all_day": False, "done": False, "url": None, **extra}
        return Deadline(id=id_, title=title, kind=kind, due=due, course_id=course, **values)

    def todo(id_: str, title: str, priority: str | None, days: int | None, course=None) -> Todo:
        return Todo(
            id=id_,
            title=title,
            priority=priority,
            planned=None if days is None else at(days),
            all_day=days is not None,
            done=False,
            course_id=course,
            url=None,
        )

    return {
        "courses": [
            Course(id=id_, name=name, semester="WS", status="Active")
            for id_, name in COURSES.items()
        ],
        "deadlines": [
            deadline("d1", "Exercise sheet 4", "Assignment", at(1, time(23, 59)), "stat"),
            deadline("d2", "Schema design quiz", "Exam", at(6, time(9, 0)), "db"),
            deadline("d3", "Project presentation", "Presentation", at(13), "web", all_day=True),
            deadline("d4", "Final exam", "Exam", at(27, time(12, 0)), "stat"),
            deadline(
                "d5", "Exercise sheet 3", "Assignment", at(-6), "stat", all_day=True, done=True
            ),
        ],
        "todos": [
            todo("t1", "Prepare questions for the quiz", "High", 0, "db"),
            todo("t2", "Review the pull request of my team", "Medium", 0, "web"),
            todo("t3", "Return library books", "Low", 3),
            todo("t4", "Tidy up lecture notes", None, None),
        ],
        "timetable": lectures,
    }
