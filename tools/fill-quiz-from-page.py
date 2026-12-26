#!/usr/bin/env python3
"""
Fill an (empty) Canvas classic quiz with questions taken from a course-site page.

The page is the single source of truth: every line of the form
"Question N: text" becomes Canvas question N. The "Question N:" prefix is
dropped (Canvas numbers questions itself) and replaced with the name of the
nearest "## ..." or "### ..." heading above it (text before any colon), so students can match
Canvas questions to the page.

The question type comes from an HTML comment on the same line (invisible on
the built page, since the site renders raw HTML):

    Question 4: Your initial visualization... <!-- upload -->
    Question 16: Is this a re-submission...? <!-- yesno -->

    Question 2: Which visualization? <!-- choice: Question 1 | Question 4 | Question 6 -->

"upload" makes a file-upload question, "yesno" a Yes/No multiple choice,
"choice: a | b | ..." a multiple choice with those options (all weighted
equally -- there is no right answer), and a line with no marker is an essay
question. Any other marker is an error.
Every question is worth 1 point (the quiz is a graded survey; grading
happens by hand).

The quiz description links to the page, using the site address in hugo.toml
(params.errorBase, or baseURL). Standard notes for students, such as image
formats and re-submission rules, are added from `quiz_notes` in the course's
tools/canvas-tools.yaml, if there are any.

The quiz is found by its exact title and must have no questions yet, so a
rerun can't create duplicates. The quiz is never published -- review it in
Canvas and publish by hand. After filling it, the script records the page as
the quiz's source, for course-log.py --sources (see fill_common.py).

Usage, from anywhere in the course repo:
    python themes/559Theme/tools/fill-quiz-from-page.py \\
        content/design-exercises/de2/index.md "Design Exercise 2: Life Expectancy (stories)"
    (add --create to actually write to Canvas; default is a dry run)
"""

import argparse
import html
import re
import sys
from pathlib import Path

import markdown

import canvas
import fill_common

# type marker (from "<!-- marker -->" on the question line) -> (Canvas question type, answers)
QUESTION_KINDS = {
    "": ("essay_question", []),
    "upload": ("file_upload_question", []),
    "yesno": ("multiple_choice_question", [("Yes", 100), ("No", 0)]),
    "choice": ("multiple_choice_question", []),  # answers come from the marker's options
}


def md_to_html(text: str) -> str:
    """Just enough markdown for question text: escape, then *em*, **strong**, and <br> passed through."""
    t = html.escape(text, quote=False)
    t = re.sub(r"&lt;br\s*/?&gt;", "<br>", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
    t = re.sub(r"\*(.+?)\*", r"<em>\1</em>", t)
    return "<p>{}</p>".format(t)


def parse_questions(page: Path) -> list[dict]:
    """Return [{num, section, text, kind}] for each 'Question N:' line, checking numbering is 1..N."""
    section = ""
    found = []
    for line in page.read_text().splitlines():
        if line.startswith(("## ", "### ")):
            section = line.lstrip("#").strip()
        m = re.match(r"Question (\d+):\s*(.+)", line)
        if m:
            text = m.group(2)
            markers = re.findall(r"<!--\s*(.*?)\s*-->", text)
            options = []
            if len(markers) == 1 and markers[0].startswith("choice:"):
                options = [o.strip() for o in markers[0][len("choice:"):].split("|") if o.strip()]
                if len(options) < 2:
                    sys.exit("error: Question {}: a choice marker needs at least 2 options".format(m.group(1)))
                markers = ["choice"]
            if len(markers) > 1 or (markers and markers[0] not in QUESTION_KINDS):
                sys.exit("error: Question {}: bad type marker(s) {} (use one of {}, or 'choice: a | b | ...')".format(
                    m.group(1), markers, ", ".join(k for k in QUESTION_KINDS if k and k != "choice")))
            text = re.sub(r"<!--.*?-->", "", text).strip()
            found.append({"num": int(m.group(1)), "section": section, "text": text,
                          "kind": markers[0] if markers else "", "options": options})
    nums = [q["num"] for q in found]
    if nums != list(range(1, len(nums) + 1)):
        sys.exit("error: questions in {} are not numbered 1..N in order: {}".format(page, nums))
    return found


def page_url(site: Path, page: Path) -> str:
    """The published address of a content page (index.md or a single file)."""
    try:
        rel = page.resolve().relative_to(site / "content")
    except ValueError:
        fill_common.die("{} is not under {}".format(page, site / "content"))
    rel = rel.parent if rel.stem in ("index", "_index") else rel.with_suffix("")
    return "{}{}/".format(fill_common.site_url(site), rel.as_posix())


def build_questions(questions: list[dict]) -> list[dict]:
    out = []
    for q in questions:
        qtype, answers = QUESTION_KINDS[q["kind"]]
        if q["kind"] == "choice":
            # no "right" answer: every option gets full weight (it's a graded survey anyway)
            answers = [(o, 100) for o in q["options"]]
        label = q["section"].split(":")[0] if q["section"] else ""
        text = "({}) {}".format(label, q["text"]) if label else q["text"]
        out.append({"question_type": qtype, "text": md_to_html(text), "answers": answers})
    return out


def question_payload(q: dict, position: int) -> dict:
    data = {
        "question[question_name]": "Question {}".format(position),
        "question[question_text]": q["text"],
        "question[question_type]": q["question_type"],
        "question[points_possible]": 1,
        "question[position]": position,
    }
    for i, (text, weight) in enumerate(q["answers"]):
        data["question[answers][{}][answer_text]".format(i)] = text
        data["question[answers][{}][answer_weight]".format(i)] = weight
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("page", type=Path, help="the course-site page (index.md) holding the questions")
    parser.add_argument("title", help="exact title of the Canvas quiz to fill")
    parser.add_argument("--create", action="store_true", help="actually write to Canvas (default: dry run)")
    parser.add_argument("--site", type=Path,
                        help="course site root (default: search upward from the current directory)")
    args = parser.parse_args()

    site = fill_common.find_site_root(args.site)
    settings = fill_common.load_settings(site)
    questions = build_questions(parse_questions(args.page))
    if not questions:
        fill_common.die("no 'Question N:' lines in {}".format(args.page))
    url = page_url(site, args.page)
    notes = settings["quiz_notes"].strip()
    description = '<p>This assignment is described at: <a href="{0}" target="_blank">{0}</a></p>{1}'.format(
        url, "\n" + markdown.markdown(notes) + "\n" if notes else "")

    print("Description:\n{}\n".format(description.strip()))
    for i, q in enumerate(questions, 1):
        kind = {"file_upload_question": "UPLOAD", "essay_question": "essay",
                "multiple_choice_question": "choice"}[q["question_type"]]
        print("{:2d}. [{}] {}".format(i, kind, re.sub(r"<[^>]+>", "", q["text"]).replace("\n", " ")))

    c = canvas.Canvas(site=site)
    quiz = fill_common.find_empty_quiz(c, args.title)
    print("\nTarget: quiz {} {!r} (published: {})".format(quiz["id"], quiz["title"], quiz["published"]))

    if not args.create:
        print("Dry run only -- pass --create to write these to Canvas.")
        return

    c.cput("quizzes/{}".format(quiz["id"]), {"quiz[description]": description})
    fill_common.add_questions(c, quiz, [question_payload(q, i) for i, q in enumerate(questions, 1)])
    fill_common.record_source(site, settings, quiz, quiz["title"], args.page, "fill-quiz-from-page.py")


if __name__ == "__main__":
    main()
