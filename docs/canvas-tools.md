# Using the Canvas tools in a course

The theme's `tools/` directory has Python scripts that move course information
between Canvas and a course repo. This page is the overview: how to set them up
and how they fit together over a semester. Each script's docstring has the
details. For the format of the generated data files, see
[data-contracts.md](data-contracts.md).

| Script | What it does | Writes to |
| --- | --- | --- |
| `files-yaml.py` | list the course's Canvas files, for readings and links | `data/files.yaml` |
| `assigns-yaml.py` | list the assignments and due dates, for `assign-link` | `data/assigns.yaml` |
| `roster-csv.py` | save the student roster | `roster.csv` |
| `fill-survey.py` | fill a quiz with questions from a YAML spec | **Canvas** |
| `fill-quiz-from-page.py` | fill a quiz with questions from a course page | **Canvas** |
| `course-log.py` | save announcements, assignments and surveys as Markdown | `course-log/` |

`canvas.py` and `fill_common.py` are modules that the others share.

Scripts that work for any course belong in the theme. Scripts with one
semester's schedule or titles in them (such as those that create a semester's
empty quizzes) belong in the course repo; they can import `canvas.py` from here.

## Setup

1. **Add these to the course repo's `.gitignore` first:**

   ```text
   .canvas.yaml
   roster.csv
   course-log/
   ```

   The first holds a token that gives access to student data, and the second is
   student data. A course log needs to be reviewed before it is shared.

2. Create an access token in Canvas (Account → Settings → New Access Token), and
   note when it expires.

3. Create `.canvas.yaml` next to `hugo.toml`:

   ```yaml
   server: canvas.wisc.edu
   course: 123456          # the number in the course's Canvas URL
   token: <the token>      # note the expiration date here
   course25: 654321        # optional: other semesters, for "-c course25"
   ```

4. Install the Python packages: `requests`, `pyyaml`, `python-dateutil`,
   `markdown`, `markdownify` and `beautifulsoup4`.

5. Optionally, create `tools/canvas-tools.yaml` with settings for the filling
   scripts. Commit this one, since it has no secrets:

   ```yaml
   quiz_notes: |           # Markdown added to quizzes filled from a page
     Please upload images as PNG, JPEG or PDF, not HEIC.
   image_folder: survey-figures               # these two are the defaults
   sources: tools/course-log-sources.yaml
   ```

Run the scripts from anywhere inside the course repo.

## During the semester: write locally, then fill Canvas

Write the questions in the repo and copy them to Canvas, so that they are in
version control and can be reused.

- **Surveys** aren't pages on the site. Write each one as a YAML spec, by
  convention in `tools/survey-specs/`, and use `fill-survey.py`.
- **Assignments with a page on the site** keep their questions on that page, as
  lines starting `Question N:`. Use `fill-quiz-from-page.py`. It gets the site's
  address from `params.errorBase` (or `baseURL`) in `hugo.toml`.

Both work the same way:

1. Create an empty classic quiz in Canvas, with its title, dates and points.
2. Run the script without `--create`. It lists the questions and changes nothing
   in Canvas.
3. Run it again with `--create`.
4. Review the quiz in Canvas and publish it there. The scripts never publish.

They refuse a quiz that already has questions, so running one twice can't
duplicate them. If filling fails partway, delete the quiz's questions in Canvas
before trying again.

**If you edit a quiz in Canvas afterwards, make the same change in the spec or
page.** Nothing does this for you, and otherwise next year's course starts from
the wrong version.

## Keep a sources list

The course log records what students saw, but Canvas doesn't know where it was
written. The sources list, `tools/course-log-sources.yaml`, connects the two:

```yaml
# DE2 Feedback Survey
quizzes/759223:
  source: tools/survey-specs/de2-feedback.yaml
  method: fill-survey.py
  drafts: [notes/de2-feedback.txt]     # add any other fields you like
```

The filling scripts add an entry whenever they fill a quiz, and never change one
that already has fields. Add entries by hand for anything made another way, such
as announcements (`discussion_topics/ID`). The key is the end of the item's
Canvas URL. Commit this file. The IDs belong to one Canvas course, so start a new
file each semester.

## End of the semester: save a log

```sh
python themes/559Theme/tools/course-log.py --sources tools/course-log-sources.yaml
```

- Do this **before the token expires** or you lose access to the course.
- It leaves out submissions, grades and student replies, but announcements are
  saved word for word and may name students or contain private links. **Read the
  log before you commit or share it.**
- To redo it after changing the sources list, add `--overwrite`.
