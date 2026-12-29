from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.sources import timetable
from app.sources.errors import SourceError

TZ = ZoneInfo("Europe/Vienna")


def parse(*events: str, hide=()):
    body = "".join(f"BEGIN:VEVENT\nUID:{i}\n{e}\nEND:VEVENT\n" for i, e in enumerate(events))
    text = f"BEGIN:VCALENDAR\nVERSION:2.0\nPRODID:test\n{body}END:VCALENDAR\n"
    return timetable.parse(
        text.replace("\n", "\r\n"),
        datetime(2027, 1, 1, tzinfo=TZ),
        datetime(2027, 2, 1, tzinfo=TZ),
        TZ,
        hide,
    )


def test_long_summary_is_split():
    [row] = parse(
        "DTSTART:20270111T071500Z\nDTEND:20270111T094500Z\n"
        "SUMMARY:Database Systems (-123456) (Integrierte Lehrveranstaltung (IL))\\, "
        "Example Ada\\, Standardgruppe\\, .\\, AB12c AB12c.EG.002 (XYZ 2024)\n"
        "LOCATION:.\\, AB12c AB12c.EG.002"
    )
    assert (row.title, row.kind) == ("Database Systems", "IL")
    assert (row.lecturer, row.room) == ("Example Ada", "AB12c.EG.002")
    assert row.starts == datetime(2027, 1, 11, 8, 15, tzinfo=TZ)


def test_unknown_format_is_kept():
    [row] = parse("DTSTART;VALUE=DATE:20270105\nSUMMARY:Open day\nLOCATION:Main hall")
    assert (row.title, row.room, row.kind, row.all_day) == ("Open day", "Main hall", None, True)


@pytest.mark.parametrize("location", ["Ohne Ort", ".\\, Ohne Ort", "."])
def test_missing_room_is_hidden(location):
    [row] = parse(f"DTSTART;VALUE=DATE:20270105\nSUMMARY:Project\nLOCATION:{location}")
    assert row.room is None


def test_self_study_is_only_shown_with_a_room():
    event = (
        "DTSTART:2027010{}T080000\nDTEND:2027010{}T160000\n"
        "SUMMARY:Project (-123456) ({})\\, Example Ada\nLOCATION:{}"
    )
    rows = parse(
        event.format(4, 4, "Projektarbeit (PA)", "Ohne Ort"),
        event.format(5, 5, "Projektarbeit (PA)", "AB12c.EG.002"),
        event.format(6, 6, "Seminar (SE)", "Ohne Ort"),
    )
    assert [(r.starts.day, r.kind) for r in rows] == [(5, "PA"), (6, "SE")]


def test_hidden_courses_include_their_exams():
    day = "DTSTART;VALUE=DATE:20270105\nSUMMARY:"
    rows = parse(
        day + "Statistics (-123456) (Seminar (SE))\\, Example Ada",
        day + "Exam: B1 Statistics bei Ada",
        day + "Database Systems (-123456) (Seminar (SE))\\, Example Ada",
        hide=["statistics"],
    )
    assert [r.title for r in rows] == ["Database Systems"]


def test_repeating_and_cancelled_events():
    rows = parse(
        "DTSTART:20270104T080000\nDTEND:20270104T090000\nRRULE:FREQ=WEEKLY;COUNT=3\nSUMMARY:Lab",
        "DTSTART:20270105T080000\nDTEND:20270105T090000\nSTATUS:CANCELLED\nSUMMARY:Gone",
    )
    assert [r.starts.day for r in rows] == [4, 11, 18]
    assert rows[0].starts == datetime(2027, 1, 4, 8, tzinfo=TZ)


def test_login_page_instead_of_calendar():
    with pytest.raises(SourceError, match="did not return a calendar"):
        timetable.parse("<html>Sign in</html>", datetime.now(TZ), datetime.now(TZ), TZ)
