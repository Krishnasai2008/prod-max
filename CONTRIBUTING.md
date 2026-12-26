# Working on pm

```sh
git clone https://github.com/Krishnasai2008/prod-max && cd prod-max
uv run pm demo                                    # the app with example data
uv run python -m unittest discover -s tests       # all tests, about a minute; needs Node 22 for the app's part
uvx ruff check .
```

`PM_DB=/tmp/x.db` uses another database, and `PM_NOW=2026-11-09T10:00:00` pretends a time. Every push is tested on Linux, macOS and
Windows, installers included.

## Where things are

| Path | What is there |
|---|---|
| `pm/cli/` | the commands, one file per area; `parser.py` has all their options, `__init__.py` the list and the help |
| `pm/api/` | what the app asks for, one file per area; `__init__.py` has the routes |
| `pm/ui/` | the app: one plain JavaScript file per screen, no build step |
| `pm/web.py`, `pm/key.py` | the local web server, and who may use it |
| `pm/db.py` | the database: schema, upgrades, settings |
| `pm/tasks.py`, `calibrate.py`, `risk.py`, `week.py` | tasks and time, learning your bias, the simulation, your hours |
| `pm/accuracy.py`, `weekly.py`, `feeds.py`, `ics.py` | forecasts against outcomes, the weekly review, calendars |
| `pm/study.py`, `mock.py`, `practice.py`, `generators/` | reviews, tests, generated problems |
| `pm/watch.py`, `service.py`, `system.py` | the background program, and what differs per operating system |
| `notes-site/` | the separate notes site, with a guide of its own |

The command line and the app both call the same functions, so put logic in a module of its own and keep `cli/` and `api/` thin.

## House rules

- Only the Python standard library and `fsrs`. A new dependency needs a very good reason.
- A mistake a person can make raises `ValueError` with a sentence that says what to do; it is shown as it is.
- Changing the database: add to `SCHEMA` (and `_add_column` for older ones), raise `VERSION`, and add a test that upgrades an old one.
- Text from people goes through `esc()` in the app. A route phones may use has to be added to `_PHONE` in `web.py`; think about it.
- Every fix comes with a test that fails without it. Tests don't use the network or the real home folder.
- Short plain sentences, in the app and in the docs. A line in `CHANGELOG.md` for what people will notice.

## A release

Raise `version` in `pyproject.toml`, finish the section in `CHANGELOG.md`, and publish a GitHub release named `vX.Y.Z` from `main`.
The installers pick it up from there.
