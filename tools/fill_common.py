"""
Shared by the scripts that fill Canvas quizzes (`fill-survey.py` and
`fill-quiz-from-page.py`): finding the site, its settings, and the target quiz,
adding the questions, and recording where the quiz came from.

Settings are optional, in ``tools/canvas-tools.yaml`` in the course repo (commit
it; it has no secrets, unlike ``.canvas.yaml``)::

    quiz_notes: |                # Markdown, added to the description of quizzes
      Please upload a PNG ...    # filled from a page (default: nothing)
    image_folder: survey-figures # Canvas Files folder for survey images
    sources: tools/course-log-sources.yaml   # where filled quizzes are recorded

See docs/canvas-tools.md for how these scripts fit together.
"""

import re
import sys
import tomllib
from pathlib import Path
from typing import NoReturn

import yaml

import canvas

SETTINGS_FILE = "tools/canvas-tools.yaml"
DEFAULTS = {
    "quiz_notes": "",
    "image_folder": "survey-figures",
    "sources": "tools/course-log-sources.yaml",
}


def die(message: str) -> NoReturn:
    """Print an error and exit non-zero."""
    print("error: {}".format(message), file=sys.stderr)
    sys.exit(1)


def find_site_root(site: Path | None = None) -> Path:
    """`site`, or the first directory at or above the current one with hugo.toml."""
    if site:
        return site.resolve()
    here = Path.cwd().resolve()
    for candidate in [here, *here.parents]:
        if (candidate / "hugo.toml").is_file():
            return candidate
    die("could not find the site root (no hugo.toml at or above {}). "
        "Run this from inside the course repo, or pass --site.".format(here))


def load_settings(site: Path) -> dict:
    path = site / SETTINGS_FILE
    given = yaml.safe_load(path.read_text(encoding="utf-8")) or {} if path.is_file() else {}
    if not isinstance(given, dict):
        die("{} should be a map of settings".format(path))
    unknown = given.keys() - DEFAULTS.keys()
    if unknown:
        die("{}: unknown setting(s) {} (known: {})".format(
            path, ", ".join(sorted(unknown)), ", ".join(DEFAULTS)))
    return {**DEFAULTS, **given}


def site_url(site: Path) -> str:
    """The published site's address: params.errorBase or baseURL in hugo.toml."""
    config = tomllib.loads((site / "hugo.toml").read_text(encoding="utf-8"))
    params = {k.lower(): v for k, v in (config.get("params") or config.get("Params") or {}).items()}
    top = {k.lower(): v for k, v in config.items()}
    for url in (params.get("errorbase"), top.get("baseurl")):
        if url and str(url).startswith("http"):
            return str(url).rstrip("/") + "/"
    die("hugo.toml has no full site address (set params.errorBase or baseURL)")


def find_empty_quiz(c: canvas.Canvas, title: str) -> dict:
    """The one quiz with exactly this title; an error if it already has questions."""
    matches = [q for q in c.creq("quizzes", no_cache=True) or [] if q["title"] == title]
    if len(matches) != 1:
        die("expected exactly one quiz titled {!r}, found {}".format(title, len(matches)))
    quiz = matches[0]
    # quiz["question_count"] is stale until the quiz is saved in Canvas, so count the questions
    existing = c.creq("quizzes/{}/questions".format(quiz["id"]), no_cache=True)
    if existing:
        die("quiz {} already has {} questions -- refusing to add more".format(quiz["id"], len(existing)))
    return quiz


def add_questions(c: canvas.Canvas, quiz: dict, payloads: list[dict]):
    """Add the questions in order, then check that Canvas has all of them."""
    path = "quizzes/{}/questions".format(quiz["id"])
    for i, payload in enumerate(payloads, 1):
        try:
            c.cpost(path, payload)
        except Exception as e:
            die("adding question {} of {} failed: {}\nThe quiz is only partly filled. Delete its "
                "questions in Canvas before trying again.".format(i, len(payloads), e))
    count = len(c.creq(path, no_cache=True) or [])
    if count != len(payloads):
        die("sent {} questions but Canvas has {} -- check the quiz".format(len(payloads), count))
    print("Added {} questions. Review the quiz in Canvas.{}".format(
        count, "" if quiz.get("published") else " It is still unpublished."))


def record_source(site: Path, settings: dict, quiz: dict, title: str, source: Path, method: str):
    """Note the quiz's source file in the --sources file for course-log.py.

    Edits the text, so comments and hand edits survive. An entry that already has
    fields is left alone; an empty one is filled in.
    """
    path = site / settings["sources"]
    key = "quizzes/{}".format(quiz["id"])
    text = path.read_text(encoding="utf-8") if path.is_file() else (
        "# Where each Canvas item was authored, for `course-log.py --sources`.\n")
    entries = yaml.safe_load(text) or {}
    if entries.get(key):
        print("{} already has an entry for {}; not changed".format(settings["sources"], key))
        return
    source = source.resolve()
    if source.is_relative_to(site):
        source = source.relative_to(site)
    entry = yaml.safe_dump({key: {"source": source.as_posix(), "method": method}},
                           sort_keys=False, allow_unicode=True, width=1000)
    if key in entries:
        new, n = re.subn(r"^{}:[ \t]*(?:null|~|\{{\}})?[ \t]*(?:#.*)?\n?$".format(re.escape(key)),
                         lambda m: entry, text, count=1, flags=re.M)
    else:
        new, n = "{}\n\n# {}\n{}".format(text.rstrip("\n"), " ".join(title.split()), entry), 1
    if not n or (yaml.safe_load(new) or {}).get(key) is None:
        print("WARNING: could not add this to {}:\n{}".format(settings["sources"], entry), file=sys.stderr)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(new, encoding="utf-8")
    print("Recorded the source in {}".format(settings["sources"]))
