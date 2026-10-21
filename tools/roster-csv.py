#!/usr/bin/env python3
"""
Write the course's student roster from Canvas to a CSV file.

Run it from anywhere inside the course repo::

    python themes/559Theme/tools/roster-csv.py            # -> ./roster.csv
    python themes/559Theme/tools/roster-csv.py -o foo.csv
    python themes/559Theme/tools/roster-csv.py -c 476055 -o roster25.csv
    python themes/559Theme/tools/roster-csv.py -c course25 -o roster25.csv

The script locates the site root by walking up from the current directory
looking for ``hugo.toml`` (override with ``--site``) and reads students
through `canvas.Canvas` (which in turn reads `.canvas.yaml` at that same
site root). ``--course`` overrides the course ID from ``.canvas.yaml``, e.g.
to pull a previous semester's roster with the same token. It takes either a
numeric Canvas course ID or the name of a key in ``.canvas.yaml`` (such as
``course25``) whose value is the ID.

Only student enrollments that are active or invited are included. Asking
Canvas for ``enrollment_type=student`` already leaves out instructional
staff (teachers, TAs, designers) and the "Test Student" (whose enrollment
type is ``StudentViewEnrollment``). A name check is a second safeguard
against the test student.

The output is one row per student, sorted by ``sortable_name``:

- ``name``, ``sortable_name``, ``short_name`` (display/preferred name),
  ``pronouns``
- ``email``, ``login_id`` (usually the NetID), ``sis_user_id`` (campus ID),
  ``canvas_id``
- ``enrollment_state`` (active/invited), ``enrolled_at`` and
  ``last_activity_at`` (local time, blank if never)

The roster is student PII: keep it out of git (the course repo's
``.gitignore`` lists ``roster.csv``).
"""

import argparse
import csv
import sys
from pathlib import Path
from typing import NoReturn

from dateutil.parser import isoparse

import canvas

COLUMNS = [
    "name", "sortable_name", "short_name", "pronouns",
    "email", "login_id", "sis_user_id", "canvas_id",
    "enrollment_state", "enrolled_at", "last_activity_at",
]

TEST_STUDENT_NAME = "Test Student"


def die(message: str) -> NoReturn:
    """Print an error and exit non-zero."""
    print("error: {}".format(message), file=sys.stderr)
    sys.exit(1)


def find_site_root(start: Path) -> Path:
    """Walk up from `start` looking for the Hugo site root (has hugo.toml)."""
    for candidate in [start, *start.parents]:
        if (candidate / "hugo.toml").is_file():
            return candidate
    die(
        "could not find the site root (no hugo.toml at or above {}). "
        "Run this from inside the course repo, or pass --site.".format(start)
    )


def local_time(stamp: str | None) -> str:
    """Canvas ISO timestamp -> 'YYYY-MM-DD HH:MM' in local time ('' if None)."""
    if not stamp:
        return ""
    return "{:%Y-%m-%d %H:%M}".format(isoparse(stamp).astimezone())


def fetch_students(c: canvas.Canvas) -> list[dict]:
    """Active and invited students, with their emails and enrollments."""
    return c.creq("users", params={
        "enrollment_type[]": "student",
        "enrollment_state[]": ["active", "invited"],
        "include[]": ["email", "enrollments"],
    }) or []


def roster_row(user: dict) -> dict | None:
    """One CSV row for `user`, or None if it's the test student."""
    enrollments = [e for e in user.get("enrollments") or []
                   if e.get("type") == "StudentEnrollment"]
    if user.get("name") == TEST_STUDENT_NAME or not enrollments:
        return None
    # A student in several sections has one enrollment per section.
    states = sorted({e.get("enrollment_state", "") for e in enrollments})
    created = min((e["created_at"] for e in enrollments if e.get("created_at")), default=None)
    active = max((e["last_activity_at"] for e in enrollments if e.get("last_activity_at")), default=None)
    return {
        "name": user.get("name", ""),
        "sortable_name": user.get("sortable_name", ""),
        "short_name": user.get("short_name", ""),
        "pronouns": user.get("pronouns") or "",
        "email": user.get("email") or "",
        "login_id": user.get("login_id") or "",
        "sis_user_id": user.get("sis_user_id") or "",
        "canvas_id": user["id"],
        "enrollment_state": "/".join(states),
        "enrolled_at": local_time(created),
        "last_activity_at": local_time(active),
    }


def write_roster(c: canvas.Canvas, path: Path):
    users = fetch_students(c)
    rows = [r for r in map(roster_row, users) if r is not None]
    skipped = len(users) - len(rows)
    rows.sort(key=lambda r: r["sortable_name"].lower())
    with open(path, "w", newline="") as fo:
        writer = csv.DictWriter(fo, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print("Wrote {} students to {}{}".format(
        len(rows), path, " (skipped {})".format(skipped) if skipped else ""))


def resolve_course(site: Path, course: str | None) -> str | None:
    """A numeric course ID as-is; otherwise look it up as a .canvas.yaml key."""
    if course is None or course.isdigit():
        return course
    config = canvas._load_config(site)
    if course not in config:
        die("{!r} is neither a course ID nor a key in {}".format(
            course, site / canvas.CONFIG_FILENAME))
    return str(config[course])


def main():
    parser = argparse.ArgumentParser(description=(__doc__ or "").strip().split("\n")[0])
    parser.add_argument(
        "--site",
        type=Path,
        help="course site root (default: search upward from the current directory)",
    )
    parser.add_argument(
        "-o", "--output",
        type=Path,
        default=Path("roster.csv"),
        help="CSV file to write (default: roster.csv in the current directory)",
    )
    parser.add_argument(
        "-c", "--course",
        help="Canvas course ID, or a key in .canvas.yaml naming one, e.g. course25 "
             "(default: `course` from .canvas.yaml)",
    )
    args = parser.parse_args()

    site = args.site.resolve() if args.site else find_site_root(Path.cwd().resolve())
    print("site root: {}".format(site))

    c = canvas.Canvas(site=site, course=resolve_course(site, args.course))
    print("course: {}".format(c.course))
    write_roster(c, args.output)


if __name__ == "__main__":
    main()
