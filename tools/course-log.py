#!/usr/bin/env python3
"""
Save a Canvas course's announcements, assignments, surveys, discussion prompts
and pages as a directory of Markdown files: a log of what students were asked.

Run it from anywhere inside the course repo::

    python themes/559Theme/tools/course-log.py                      # -> ./course-log/
    python themes/559Theme/tools/course-log.py -o storage/log26
    python themes/559Theme/tools/course-log.py -c course25 -o storage/log25

It only reads from Canvas. ``--site`` and ``--course`` work as in
``roster-csv.py``. The output directory has:

- ``README.md`` -- an index: assignments and surveys by due date, then
  announcements by date, then discussions and pages. Assignments with no
  description (such as lecture stubs) are listed here but get no file.
- ``announcements/``, ``assignments/``, ``surveys/`` (all classic quizzes),
  ``discussions/``, ``pages/`` -- one Markdown file per item, named by date and
  title, with the dates, points, etc. as YAML front matter.
- ``images/`` -- images embedded from Canvas, so the log outlives the course
  site. Other Canvas links are kept as they are.

Surveys list every question with its type (same names as the ``fill-survey.py``
specs where there is one) and its answer choices. The correct answer is marked
in quizzes and assignments, but not in surveys, which have none.

No submissions, grades or replies are fetched. Discussions started by anyone who
isn't course staff are skipped. Staff-written text is saved as is, so it can
still name students or contain private links: read it before committing it.

``--sources FILE`` adds metadata that Canvas doesn't have, such as which local
file an item was authored in. FILE is a YAML map from a Canvas item (the end of
its URL: ``quizzes/ID``, ``assignments/ID``, ``discussion_topics/ID``, which
includes announcements, or ``pages/NAME``) to a map of any fields you like::

    quizzes/759223:
      source: tools/survey-specs/de2-feedback.yaml
      method: fill-survey.py

The fields are copied, uninterpreted, into the item's front matter under
``local:``. An empty entry is ignored; one that matches no logged item gets a
warning.

Refuses to write into a non-empty directory unless given ``--overwrite``, which
replaces files of the same name but doesn't delete anything (so an item that was
renamed or moved leaves its old file behind).

Requires `markdownify` in addition to the packages `canvas.py` needs.
"""

import argparse
import mimetypes
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NoReturn
from zoneinfo import ZoneInfo

import requests
import yaml
from bs4 import BeautifulSoup
from dateutil.parser import isoparse
from markdownify import markdownify

import canvas

LOCAL_TZ = ZoneInfo("America/Chicago")
WORKERS = 4  # parallel requests; Canvas throttles clients that send many at once

QUESTION_TYPES = {
    "essay_question": "essay",
    "file_upload_question": "upload",
    "multiple_answers_question": "multi",
    "multiple_choice_question": "choice",
    "text_only_question": "text",
}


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


def resolve_course(site: Path, course: str | None) -> str | None:
    """A numeric course ID as-is; otherwise look it up as a .canvas.yaml key."""
    if course is None or course.isdigit():
        return course
    config = canvas._load_config(site)
    if course not in config:
        die("{!r} is neither a course ID nor a key in {}".format(
            course, site / canvas.CONFIG_FILENAME))
    return str(config[course])


def local_time(stamp: str | None) -> str:
    """Canvas ISO timestamp -> 'YYYY-MM-DD HH:MM' in course time ('' if None)."""
    if not stamp:
        return ""
    return "{:%Y-%m-%d %H:%M}".format(isoparse(stamp).astimezone(LOCAL_TZ))


def table_cell(text) -> str:
    return re.sub(r"\s+", " ", str(text)).replace("|", "\\|")


def load_sources(path: Path) -> dict[str, dict]:
    """Read a --sources file: {"quizzes/123": {field: value, ...}, ...}."""
    try:
        sources = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:
        die("can't read sources file {}: {}".format(path, e))
    if not isinstance(sources, dict):
        die("{} should be a map from Canvas items to fields".format(path))
    for key, fields in sources.items():
        if fields and not isinstance(fields, dict):
            die("{}: the entry for {!r} should be a map of fields".format(path, key))
    return {str(key): fields for key, fields in sources.items() if fields}


class CourseLog:
    """Writes the log of one course into `out`."""

    def __init__(self, c: canvas.Canvas, out: Path, sources: dict[str, dict] | None = None):
        self.c = c
        self.sources = sources or {}
        self.used_sources: set[str] = set()
        self.out = out
        self.images: dict[str, str | None] = {}  # Canvas file id -> saved name
        self.used: set[Path] = set()
        self.warnings: list[str] = []

    def warn(self, message: str):
        self.warnings.append(message)
        print("WARNING: {}".format(message), file=sys.stderr)

    def fetch(self, path: str, params: dict | None = None) -> list[dict]:
        """GET a course list; a tool that is turned off is a warning, not fatal."""
        try:
            return self.c.creq(path, params=params) or []
        except canvas.CanvasAPIError as e:
            self.warn(str(e))
            return []

    # ---- HTML -> Markdown -------------------------------------------------
    def save_image(self, file_id: str) -> str | None:
        """Download a Canvas file into images/ (once); return its name there."""
        if file_id not in self.images:
            self.images[file_id] = None
            try:
                info = self.c.req("files/{}".format(file_id))
                # The url is pre-signed and may redirect to another host, so
                # fetch it without the session that carries the API token.
                r = requests.get(info["url"], timeout=canvas.TIMEOUT)
                r.raise_for_status()
                kind = r.headers.get("Content-Type", "").split(";")[0]
                if not kind.startswith("image/"):
                    raise ValueError("got {} instead of an image".format(kind or "no type"))
                stem = re.sub(r"[^\w.-]+", "-", Path(info["display_name"]).stem)
                suffix = Path(info["display_name"]).suffix or mimetypes.guess_extension(kind) or ""
                name = "{}-{}{}".format(file_id, stem, suffix)
                folder = self.out / "images"
                folder.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(r.content)
                self.images[file_id] = name
            except (canvas.CanvasAPIError, requests.RequestException, KeyError, ValueError) as e:
                self.warn("image file {} not saved: {}".format(file_id, e))
        return self.images[file_id]

    def markdown(self, html: str | None) -> str:
        """Canvas HTML -> Markdown, with Canvas-hosted images saved locally."""
        soup = BeautifulSoup(html or "", "html.parser")
        for tag in soup(["script", "style", "link"]):
            tag.decompose()
        for img in soup("img"):
            src = str(img.get("src") or "")
            hosted = src.startswith("/") or self.c.server in src
            match = re.search(r"/files/(\d+)", src)
            if hosted and match:
                name = self.save_image(match.group(1))
                if name:
                    img["src"] = "../images/{}".format(name)
        text = markdownify(str(soup), heading_style="ATX", bullets="-",
                           keep_inline_images_in=["td", "th", "li", "a", "h1", "h2", "h3", "h4"])
        text = text.replace("\xa0", " ")
        text = re.sub(r"[ \t]+$", "", text, flags=re.M)
        return re.sub(r"\n{3,}", "\n\n", text).strip()

    # ---- writing ----------------------------------------------------------
    def write(self, folder: str, date: str, title: str, meta: dict, body: str) -> str:
        """Write one item; return its path relative to the log directory."""
        slug = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:70].strip("-") or "untitled"
        base = "{}-{}".format(date[:10], slug) if date else slug
        rel, n = Path(folder) / (base + ".md"), 2
        while rel in self.used:
            rel, n = Path(folder) / "{}-{}.md".format(base, n), n + 1
        self.used.add(rel)
        front = {"title": title, **{k: v for k, v in meta.items() if v not in (None, "", [])}}
        key = str(meta.get("canvas_url") or "").partition("/courses/{}/".format(self.c.course))[2]
        if key in self.sources:
            front["local"] = self.sources[key]
            self.used_sources.add(key)
        path = self.out / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\n{}---\n\n# {}\n\n{}\n".format(
            yaml.safe_dump(front, sort_keys=False, allow_unicode=True, width=1000),
            title, body or "*(no text)*"), encoding="utf-8")
        return rel.as_posix()

    def question(self, q: dict, number: int, graded: bool) -> str:
        """One quiz question as Markdown."""
        kind = q.get("question_type") or "unknown"
        kind = QUESTION_TYPES.get(kind, kind.removesuffix("_question"))
        heading = "## Note" if kind == "text" else "## Question {} ({})".format(number, kind)
        parts = [heading, self.markdown(q.get("question_text"))]
        choices = []
        for a in q.get("answers") or []:
            text = self.markdown(a.get("html")) or str(a.get("text") or "").strip()
            if a.get("left") or a.get("right"):  # matching question
                text = "{} = {}".format(a.get("left", ""), a.get("right", ""))
            if a.get("blank_id"):
                text = "[{}] {}".format(a["blank_id"], text)
            if not text:
                continue
            correct = graded and (a.get("weight") or 0) > 0
            choices.append("- {}{}".format(text.replace("\n", "\n  "), " **(correct)**" if correct else ""))
        if choices:
            parts.append("\n".join(choices))
        return "\n\n".join(p for p in parts if p)

    def log_quizzes(self) -> list[dict]:
        quizzes = self.fetch("quizzes")

        def questions(q):
            return self.fetch("quizzes/{}/questions".format(q["id"]))

        with ThreadPoolExecutor(WORKERS) as pool:
            all_questions = list(pool.map(questions, quizzes))
        rows = []
        for quiz, qs in zip(quizzes, all_questions):
            graded = quiz.get("quiz_type") in ("assignment", "practice_quiz")
            blocks, number = [], 0
            for q in sorted(qs, key=lambda q: q.get("position") or 0):
                number += q.get("question_type") != "text_only_question"
                blocks.append(self.question(q, number, graded))
            expected = quiz.get("question_count")
            if expected is not None and expected not in (number, len(qs)):
                self.warn("{!r}: Canvas reports {} questions, got {}".format(
                    quiz["title"], expected, number))
            due = local_time(quiz.get("due_at"))
            meta = {
                "kind": quiz.get("quiz_type"),
                "due": due,
                "available_from": local_time(quiz.get("unlock_at")),
                "available_until": local_time(quiz.get("lock_at")),
                "points": quiz.get("points_possible"),
                "anonymous": quiz.get("anonymous_submissions") or None,
                "published": quiz.get("published"),
                "questions": number,
                "canvas_url": quiz.get("html_url"),
            }
            body = "\n\n".join(p for p in [self.markdown(quiz.get("description")), *blocks] if p)
            rel = self.write("surveys", due, quiz["title"], meta, body)
            rows.append({**meta, "title": quiz["title"], "file": rel})
        return rows

    def log_assignments(self) -> list[dict]:
        rows = []
        for a in self.fetch("assignments"):
            if a.get("quiz_id"):
                continue  # logged, with its questions, by log_quizzes
            due = local_time(a.get("due_at"))
            meta = {
                "kind": ", ".join(a.get("submission_types") or []),
                "due": due,
                "available_from": local_time(a.get("unlock_at")),
                "available_until": local_time(a.get("lock_at")),
                "points": a.get("points_possible"),
                "published": a.get("published"),
                "canvas_url": a.get("html_url"),
            }
            body = self.markdown(a.get("description"))
            rel = self.write("assignments", due, a["name"], meta, body) if body else None
            rows.append({**meta, "title": a["name"], "file": rel})
        return rows

    def log_topics(self, folder: str, topics: list[dict]) -> list[dict]:
        rows = []
        for t in topics:
            date = local_time(t.get("posted_at") or t.get("delayed_post_at"))
            meta = {"posted": date, "published": t.get("published"), "canvas_url": t.get("html_url")}
            rel = self.write(folder, date, t["title"], meta, self.markdown(t.get("message")))
            rows.append({**meta, "title": t["title"], "file": rel})
        return rows

    def log_discussions(self) -> list[dict]:
        topics = self.fetch("discussion_topics")
        staff = {u["id"] for u in self.fetch(
            "users", {"enrollment_type[]": ["teacher", "ta", "designer"]})}
        mine = [t for t in topics if (t.get("author") or {}).get("id") in staff]
        if len(mine) < len(topics):
            print("Skipped {} discussion(s) not started by course staff".format(len(topics) - len(mine)))
        return self.log_topics("discussions", mine)

    def log_pages(self) -> list[dict]:
        rows = []
        for p in self.fetch("pages", {"include[]": "body"}):
            date = local_time(p.get("updated_at"))
            meta = {"updated": date, "published": p.get("published"), "canvas_url": p.get("html_url")}
            rel = self.write("pages", "", p["title"], meta, self.markdown(p.get("body")))
            rows.append({**meta, "title": p["title"], "file": rel})
        return rows

    def write_index(self, name: str, sections: list[tuple[str, str, list[dict]]]):
        """README.md: one table per section, sorted by the section's date field."""
        lines = ["# Course log: {}".format(name), "",
                 "Generated from Canvas course {} by `course-log.py`.".format(self.c.course)]
        for heading, field, rows in sections:
            if not rows:
                continue
            graded = field == "due"
            lines += ["", "## {}".format(heading), ""]
            if graded:
                lines += ["| Due | Title | Kind | Points | Questions |", "| --- | --- | --- | --- | --- |"]
            else:
                lines += ["| {} | Title |".format(field.capitalize()), "| --- | --- |"]
            for r in sorted(rows, key=lambda r: (r[field] or "9999", r["title"])):
                title = table_cell(r["title"]).replace("[", "\\[").replace("]", "\\]")
                if r["file"]:
                    title = "[{}]({})".format(title, r["file"])
                if r.get("published") is False:
                    title += " (unpublished)"
                cells = [r[field], title]
                if graded:
                    cells += [r["kind"], r["points"], r.get("questions")]
                lines.append("| {} |".format(" | ".join(
                    table_cell("" if x is None else x) if i != 1 else x for i, x in enumerate(cells))))
        self.out.mkdir(parents=True, exist_ok=True)
        (self.out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run(self):
        course = self.c.req("courses/{}".format(self.c.course))
        work = self.log_quizzes() + self.log_assignments()
        announcements = self.log_topics(
            "announcements", self.fetch("discussion_topics", {"only_announcements": "true"}))
        discussions = self.log_discussions()
        pages = self.log_pages()
        for key in sorted(self.sources.keys() - self.used_sources):
            self.warn("sources entry {!r} matches no logged item".format(key))
        self.write_index(course["name"], [
            ("Assignments and surveys", "due", work),
            ("Announcements", "posted", announcements),
            ("Discussions", "posted", discussions),
            ("Pages", "updated", pages),
        ])
        print("\nWrote {} files and {} images to {} ({} assignments without a description "
              "are only in the index); {} warning(s)".format(
                  len(self.used) + 1, sum(v is not None for v in self.images.values()), self.out,
                  sum(r["file"] is None for r in work), len(self.warnings)))


def main():
    parser = argparse.ArgumentParser(
        description="Save a Canvas course's announcements, assignments and surveys as Markdown files.")
    parser.add_argument(
        "--site", type=Path,
        help="course site root (default: search upward from the current directory)")
    parser.add_argument(
        "-o", "--output", type=Path, default=Path("course-log"),
        help="directory to write (default: course-log in the current directory)")
    parser.add_argument(
        "-c", "--course",
        help="Canvas course ID, or a key in .canvas.yaml naming one, e.g. course25 "
             "(default: `course` from .canvas.yaml)")
    parser.add_argument(
        "--overwrite", action="store_true",
        help="write into a directory that already has files, replacing those of the same name")
    parser.add_argument(
        "--sources", type=Path,
        help="YAML file of extra metadata per Canvas item (see the docstring)")
    args = parser.parse_args()

    if args.output.exists() and not args.output.is_dir():
        die("{} is not a directory".format(args.output))
    if args.output.is_dir() and any(args.output.iterdir()) and not args.overwrite:
        die("{} is not empty (use --overwrite to write into it anyway)".format(args.output))

    sources = load_sources(args.sources) if args.sources else {}
    site = args.site.resolve() if args.site else find_site_root(Path.cwd().resolve())
    c = canvas.Canvas(site=site, course=resolve_course(site, args.course))
    print("site root: {}\ncourse: {}".format(site, c.course))
    CourseLog(c, args.output, sources).run()


if __name__ == "__main__":
    main()
