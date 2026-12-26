# pm: a planner that learns how long things really take

You guess an assignment takes 2 hours, and it takes 4. `pm` notices, corrects your next guesses, and tells you
which deadlines are in danger while there is still time. It also plans your day, schedules your flashcard
reviews and searches your course files. It runs on your own computer, in the terminal or as an app in your browser.

![Adding a task in the app, seeing the risk of each deadline, and starting the timer](docs/demo.gif)

## Install

**Linux or macOS**, in a terminal:

```sh
curl -LsSf https://raw.githubusercontent.com/Krishnasai2008/prod-max/main/install.sh | sh
```

**Windows 10 or 11**, in PowerShell:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/Krishnasai2008/prod-max/main/install.ps1 | iex"
```

It needs no administrator, git or Python: it installs [uv](https://docs.astral.sh/uv/), which brings its own Python,
then `pm`, then asks a few questions (`pm setup`). Every question can be skipped, and you can run `pm setup` again at
any time. Only curious? `pm demo` opens an example term to look around in.
**To update, run the same line again**; your data and settings stay. You get the latest release
([what changed](CHANGELOG.md)); to go back to an older one, set `PM_VERSION`, like `PM_VERSION=0.18.0`, before the line.

Something not working? `pm doctor` shows what is set up and how to fix what isn't; if that doesn't help,
[report the problem](https://github.com/Krishnasai2008/prod-max/issues/new/choose). Step-by-step guides with the
optional parts: [Linux](SETUP-linux.md), [macOS](SETUP-mac.md), [Windows](SETUP-windows.md).

## Use it

```sh
pm add "Maths problem set" --est 2h --due fri
pm                            # what to do today
pm risk                       # chance each deadline slips, and when to start
pm start 1                    # and pm stop, pm done 1: this teaches pm how long things take you
pm app                        # the same in your browser
```

- **Time tracking.** It learns how far off your time estimates are, per kind of work.
- **Deadline risk.** It simulates the chance that each deadline slips and tells you when to start, and it keeps score of how
  often it was right (`pm accuracy`).
- **Daily plan.** It plans your day around your sharpest hours, and knows your days off.
- **Little typing.** Deadlines come from your calendar and move along with it, weekly tasks repeat, and flashcards come from Anki or your notes.
- **On your phone** at home: scan a code, and your tasks and reviews are there.
- **Studying.** It schedules spaced-repetition reviews of your own notes, and checks how well you know what you know.
- **Optional extras**, off until you want them: mock exams, generated practice problems, a study contest with friends.
- **Bug tracking.** `pm run -- make test` logs failing commands and keeps the diff that fixed them.
- **Files.** It indexes your downloads for full-text search, scans included, and nudges you when a task should start.

## Read more

| You want | Read |
|---|---|
| Answers to common questions | [docs/faq.md](docs/faq.md) |
| Your first day, in 15 minutes | [docs/quick-start.md](docs/quick-start.md) |
| Each screen of the app | [docs/app-guide.md](docs/app-guide.md) |
| How and why each feature works, with examples | [docs/usage-guide.md](docs/usage-guide.md) |
| Every command and setting | [docs/reference.md](docs/reference.md) |
| Your own notes site, with stats on your phone | [notes-site/README.md](notes-site/README.md) |

## Your data

Everything is in one file on your computer (`pm doctor` shows where), and the background service copies it once a day. Four things can send data
off your machine, and each is off until you set it up: the stats push to your notes site (`notes_url`), the scoreboard
([Versus](docs/reference.md#versus): numbers per day only), prompts to a model (`llm_cmd`: parts of your notes and
questions go to whatever that command talks to), and the LearnHarness plugin (what its tools return goes to
LearnHarness's model provider). The daemon also reads your study clock and phone inbox from the notes site.

## Uninstall

```sh
pm service remove             # stops the background programs
pm app --remove               # takes the icon away, if you added one
uv tool uninstall prod-max
```

Your database stays until you delete its folder.

## Development

[CONTRIBUTING.md](CONTRIBUTING.md) says where things are. Trying `pm` out with other people?
[docs/testing-with-people.md](docs/testing-with-people.md) is a plan for that.

In a clone, `uv run pm <cmd>` runs the code without installing, and `uv tool install --editable .` installs it so that
your changes take effect at once. Tests: `uv run python -m unittest discover -s tests` (standard library only, plus
Node 22 or newer for the app's JavaScript). They run on Linux, macOS and Windows for every push.
