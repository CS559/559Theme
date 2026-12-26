#!/usr/bin/env python3
"""
Fill an (empty) Canvas classic quiz -- a weekly survey or seek-and-find -- from a YAML spec.

Surveys aren't pages on the course site, so their questions live in a spec file in the
course repo (by convention in tools/survey-specs/). Unlike fill-quiz-from-page.py, this handles the
question types surveys need:

    essay    essay question (default)
    upload   file-upload question
    multi    multiple-answers question ("check all that apply"); needs `answers:`
    choice   multiple-choice question (pick one); needs `answers:`
    text     a "Text (no question)" item: a note between questions, worth 0 points

Any item may have `image:` (a PNG path relative to the site root) and `alt:`; the image is
uploaded to the course Files (folder "survey-figures", or `image_folder` in the course's
tools/canvas-tools.yaml) and shown above the item's text.
Text fields are Markdown.

Spec format (YAML):

    match_title: "Seek and Find 3: Comparison (SF4)"   # the existing Canvas quiz
    title: "Seek and Find 3: Color"                    # optional: rename it
    description: |                                     # Markdown; becomes the quiz description
      ...
    items:
      - type: upload
        text: Upload the image ...
      - text: Where did you find it? ...               # essay
      - type: multi
        text: AI use on this assignment (check all that apply)
        answers: [None, Tools only, ...]

Safety, as in fill-quiz-from-page.py: the quiz is found by exact title and must have no
questions yet (so a rerun can't duplicate), and it refuses a published quiz unless
--allow-published. It never publishes. The default is a dry run, which also writes
<spec>.preview.html so you can see the survey in a browser before touching Canvas. After
filling the quiz, it records the spec as the quiz's source, for course-log.py --sources
(see fill_common.py).

Usage, from anywhere in the course repo:
    python themes/559Theme/tools/fill-survey.py tools/survey-specs/rs3.yaml            # dry run + preview
    python themes/559Theme/tools/fill-survey.py tools/survey-specs/rs3.yaml --create   # write to Canvas
"""

import argparse
import html
import mimetypes
import os
import re
import sys
from pathlib import Path

import requests
import yaml

import canvas
import fill_common

TYPES = {"essay": "essay_question", "upload": "file_upload_question",
         "multi": "multiple_answers_question", "choice": "multiple_choice_question",
         "text": "text_only_question"}

try:
    import markdown as _markdown

    def md(text: str) -> str:
        return _markdown.markdown(text.strip(), extensions=["sane_lists"])
except ImportError:  # minimal fallback: paragraphs, **bold**, *em*, [links](url), > quotes
    def md(text: str) -> str:
        out = []
        for block in re.split(r"\n\s*\n", text.strip()):
            quote = all(l.startswith(">") for l in block.splitlines())
            if quote:
                block = "\n".join(l[1:].lstrip() for l in block.splitlines())
            t = html.escape(block, quote=False)
            t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2">\1</a>', t)
            t = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", t)
            t = re.sub(r"\*(.+?)\*", r"<em>\1</em>", t)
            t = "<p>{}</p>".format(t.replace("\n", " "))
            out.append("<blockquote>{}</blockquote>".format(t) if quote else t)
        return "\n".join(out)


def load_spec(path: Path, site: Path) -> dict:
    spec = yaml.safe_load(path.read_text())
    for key in ("match_title", "description", "items"):
        if key not in spec:
            sys.exit("error: {} has no {!r}".format(path, key))
    for i, item in enumerate(spec["items"], 1):
        item.setdefault("type", "essay")
        if item["type"] not in TYPES:
            sys.exit("error: item {}: unknown type {!r} (use {})".format(i, item["type"], ", ".join(TYPES)))
        if item["type"] in ("multi", "choice") and not item.get("answers"):
            sys.exit("error: item {}: a {} item needs answers".format(i, item["type"]))
        if item.get("image") and not (site / item["image"]).is_file():
            sys.exit("error: item {}: image not found: {}".format(i, item["image"]))
    return spec


def item_html(item: dict, img_src: str | None) -> str:
    parts = []
    if item.get("image"):
        parts.append('<p><img src="{}" alt="{}" style="max-width: 100%;"></p>'.format(
            img_src or item["image"], html.escape(item.get("alt", ""))))
    parts.append(md(item["text"]))
    return "\n".join(parts)


def write_preview(spec: dict, path: Path, site: Path):
    """A static HTML page approximating the Canvas survey (images shown from local paths)."""
    rows, n = [], 0
    for item in spec["items"]:
        img = os.path.relpath(site / item["image"], path.resolve().parent) if item.get("image") else None
        body = item_html(item, img)
        if item["type"] == "text":
            rows.append('<div class="note">{}</div>'.format(body))
            continue
        n += 1
        if item["type"] in ("multi", "choice"):
            box = "checkbox" if item["type"] == "multi" else 'radio" name="q{}'.format(n)
            body += "".join('<label><input type="{}"> {}</label><br>'.format(box, html.escape(a))
                            for a in item["answers"])
        elif item["type"] == "upload":
            body += '<p><button>Upload file</button></p>'
        else:
            body += "<textarea rows=5></textarea>"
        rows.append('<div class="q"><div class="qn">Question {}</div>{}</div>'.format(n, body))
    page = """<!doctype html><meta charset="utf-8"><title>{t}</title>
<style>body{{font:15px/1.45 system-ui,sans-serif;max-width:760px;margin:2em auto;padding:0 16px;color:#222}}
.q,.note,.desc{{border:1px solid #ccc;border-radius:6px;padding:12px 16px;margin:14px 0}}
.qn{{font-weight:600;background:#f2f2f2;margin:-12px -16px 10px;padding:6px 16px}}
.note{{background:#fafafa}} textarea{{width:100%}} blockquote{{margin:0 0 0 1em;color:#444}}</style>
<h1>{t}</h1><div class="desc">{d}</div>{rows}""".format(
        t=html.escape(spec.get("title", spec["match_title"])), d=md(spec["description"]),
        rows="\n".join(rows))
    path.write_text(page)


def upload_image(c, path: Path, folder: str) -> int:
    """Upload a file to the course Files (3-step Canvas upload); return its file id."""
    step1 = c.cpost("files", {"name": path.name, "size": path.stat().st_size,
                              "content_type": mimetypes.guess_type(path.name)[0] or "image/png",
                              "parent_folder_path": folder, "on_duplicate": "rename"})
    with path.open("rb") as f:
        r = requests.post(step1["upload_url"], data=step1.get("upload_params", {}),
                          files={"file": (path.name, f)}, allow_redirects=False, timeout=60)
    if r.status_code in (301, 302, 303):
        r = c._session.get(r.headers["Location"], timeout=60)
    r.raise_for_status()
    return r.json()["id"]


def question_payload(item: dict, text_html: str, position: int, number: int) -> dict:
    is_text = item["type"] == "text"
    data = {
        "question[question_name]": "Note" if is_text else "Question {}".format(number),
        "question[question_text]": text_html,
        "question[question_type]": TYPES[item["type"]],
        "question[points_possible]": 0 if is_text else 1,
        "question[position]": position,
    }
    for i, a in enumerate(item.get("answers", [])):
        data["question[answers][{}][answer_text]".format(i)] = a
        data["question[answers][{}][answer_weight]".format(i)] = 100  # graded survey: no "right" answer
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spec", type=Path)
    parser.add_argument("--create", action="store_true", help="write to Canvas (default: dry run)")
    parser.add_argument("--allow-published", action="store_true", help="fill a quiz that is already published")
    parser.add_argument("--site", type=Path,
                        help="course site root (default: search upward from the current directory)")
    args = parser.parse_args()

    site = fill_common.find_site_root(args.site)
    settings = fill_common.load_settings(site)
    spec = load_spec(args.spec, site)
    preview = args.spec.with_suffix(".preview.html")
    write_preview(spec, preview, site)
    n = 0
    for item in spec["items"]:
        n += item["type"] != "text"
        label = "note" if item["type"] == "text" else "{:2d}".format(n)
        first = re.sub(r"\s+", " ", item["text"]).strip()[:90]
        print("{:>4} [{:6}] {}{}".format(label, item["type"], first, "  +image" if item.get("image") else ""))
    print("\nPreview written to {}".format(preview))

    c = canvas.Canvas(site=site)
    quiz = fill_common.find_empty_quiz(c, spec["match_title"])
    if quiz["published"] and not args.allow_published:
        sys.exit("error: quiz {} is published (students may see it) -- pass --allow-published to proceed".format(quiz["id"]))
    print("Target: quiz {} {!r} (published: {}, type: {})".format(
        quiz["id"], quiz["title"], quiz["published"], quiz.get("quiz_type")))
    if spec.get("title") and spec["title"] != quiz["title"]:
        print("Will rename to {!r}".format(spec["title"]))

    if not args.create:
        print("Dry run only -- pass --create to write to Canvas.")
        return

    quiz_update = {"quiz[description]": md(spec["description"])}
    if spec.get("title"):
        quiz_update["quiz[title]"] = spec["title"]
    c.cput("quizzes/{}".format(quiz["id"]), quiz_update)

    payloads, n = [], 0
    for pos, item in enumerate(spec["items"], 1):
        src = None
        if item.get("image"):
            fid = upload_image(c, site / item["image"], settings["image_folder"])
            src = "https://{}/courses/{}/files/{}/preview".format(c.server, c.course, fid)
            print("uploaded {} as file {}".format(item["image"], fid))
        n += item["type"] != "text"
        payloads.append(question_payload(item, item_html(item, src), pos, n))
    fill_common.add_questions(c, quiz, payloads)
    fill_common.record_source(site, settings, quiz, spec.get("title", quiz["title"]),
                              args.spec, "fill-survey.py")


if __name__ == "__main__":
    main()
