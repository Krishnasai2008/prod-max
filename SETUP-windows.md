# Setting up pm on Windows

This guide takes you from nothing to a fully working `pm` on Windows 10 or 11. It has the same steps as the
[Linux guide](SETUP-linux.md). Steps 1–6 are the core (about 10 minutes). Steps 7–12 are optional; each one adds a
feature, and `pm` works without it. Commands are for PowerShell, which the Terminal app opens by default.
The [reference](docs/reference.md) has every command and setting in full, and the
[usage guide](docs/usage-guide.md) explains why things work the way they do.

**Joining a friend's scoreboard?** Do steps 1, 2, 4 and 11. The rest can wait.

If something doesn't work, look at `pm doctor` first, then at [Windows questions](#windows-questions).

| Step | What you get | Needed? |
|---|---|---|
| [1. Install](#1-install) | the `pm` command | yes |
| [2. Your day](#2-your-day) | plans that fit your hours | yes |
| [3. Files and courses](#3-files-and-courses) | search over your downloads, tagged by course | recommended |
| [4. The daemon](#4-the-daemon) | indexing, nudges and pushes in the background | recommended |
| [5. The app](#5-the-app) | the planner in your browser | recommended |
| [6. First tasks and topics](#6-first-tasks-and-topics) | something to plan and review | yes |
| [7. The notes site](#7-the-notes-site) | stats and a planner box on your phone | optional |
| [8. A model (`llm_cmd`)](#8-a-model-llm_cmd) | spot-the-error cards, question variants, drafts | optional |
| [9. LearnHarness](#9-learnharness) | a tutor that knows your topics | optional |
| [10. Backups](#10-backups) | a copy you can restore | recommended |
| [11. Join a scoreboard](#11-join-a-scoreboard) | a daily study contest with friends | optional |
| [12. Host a scoreboard](#12-host-a-scoreboard) | the site your friends' `pm` syncs with | optional |

**Already using pm and just updated?** Run `pm doctor` and go through the steps for anything it says is not set.

---

## 1. Install

Open **Terminal** (or PowerShell) from the Start menu, not as administrator, and paste:

```powershell
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/Krishnasai2008/prod-max/main/install.ps1 | iex"
```

This installs [uv](https://docs.astral.sh/uv/) if you don't have it (it brings its own Python), then `pm`, and then
starts `pm setup`, which asks about steps 2, 3, 4, 5, 7, 8 and 11 below. Enter keeps the suggested answer, every
optional step can be skipped, and `pm setup` can be run again at any time. You need no administrator, git or Python.

Then **open a new terminal window**, so Windows finds `pm`, and check:

```powershell
pm doctor
```

If you answered everything in the setup, go on with [step 6](#6-first-tasks-and-topics). The other steps explain each
part, and how to change it by hand.

The database is `%LOCALAPPDATA%\prod-max\pm.db` (paste `%LOCALAPPDATA%\prod-max` into Explorer's address bar to see the
folder). Everything `pm` knows lives in that one file.

`pm doctor` marks the optional programs that are missing and prints the command that installs each:

| Program | Install | Used for |
|---|---|---|
| `pdftotext`, `pdfinfo`, `pdftoppm` | `winget install --id oschwartz10612.Poppler -e` | PDF text, page counts, PDF pages in the app |
| `tesseract` | `winget install --id UB-Mannheim.TesseractOCR -e` | text from scans and images |
| `git` | `winget install --id Git.Git -e` | the fix behind a bug in `pm run` |
| `node` | `winget install --id OpenJS.NodeJS.LTS -e` | only the LearnHarness plugin (step 9) |

After installing any of them, open a new terminal and run `pm service restart`, so the background programs find it too.

**Updating later:** run the install line again. It stops the background programs, updates `pm` and starts them again.
The first command after an update upgrades the database by itself and keeps a copy of the old one next to it
(`pm.db.v12.bak`).

## 2. Your day

Three settings shape every plan. `pm set` alone lists them all; `pm set KEY VALUE` changes one.

```powershell
pm set hours_per_day 4      # focused hours you really get per day (0.1–16)
pm set peak 09-12           # your sharpest hours; deep work is planned here
pm set nudge_hours 08-22    # desktop nudges only come in these hours
```

Be honest with `hours_per_day`: the deadline risk is simulated at that rate, so an optimistic number
gives optimistic risks. Once you have rated your energy on 10 sessions (`pm stop --energy 4`),
`pm energy` suggests a better `peak`.

## 3. Files and courses

The daemon indexes the folders in `watch` for `pm find` and the app's Files screen. On Windows, separate folders
with `;` and put the whole value in quotes:

```powershell
pm set watch "~\Downloads;D:\uni"                 # folders to index
pm set watch_ignore "~\Downloads\Data"            # folders under them to skip
pm set course_codes "os=CS F372;dbms=CS F212"
```

`~` is your user folder. If OneDrive holds your Documents, that folder is `~\OneDrive\Documents`. A file that is only in
the cloud (a cloud icon in Explorer) is found by name; its text is indexed once it has been downloaded, so `pm` never
makes OneDrive download anything.

`course_codes` tags a file with a course when its code appears in the file's name or the start of its text;
use the codes printed on your handouts. Without it, a file's course is its top folder under the watched one.

## 4. The daemon

The daemon indexes new files every 10 seconds, sends nudges when a task should start, syncs the
scoreboard (once step 11 is done) and (once step 7 is done) pushes stats every hour and picks up what you
add on your phone every 5 minutes.

```powershell
pm watch --install
```

That starts it now, without a window, and every time you sign in. `pm service status` shows whether it runs;
`pm service stop watch`, `start`, `restart` and `remove` do what they say. It is listed in Task Manager → Startup apps
as `pythonw`, and its log is `%LOCALAPPDATA%\prod-max\logs\pm-watch.log`. To try a single round by hand: `pm watch --once`.

Nudges are ordinary Windows notifications. They don't show while Do not disturb is on.

## 5. The app

```powershell
pm ui                       # opens http://127.0.0.1:8321 in your browser; Ctrl-C stops it
```

To have it always running instead:

```powershell
pm ui --install
```

`pm app --add` puts an icon in your applications menu; it starts the app when it isn't running.

Then bookmark `http://127.0.0.1:8321`, or install it from the browser's menu (Edge: … → More tools → Apps) to get it in the
Start menu. It only listens on your own machine. Press `?` in the app for its keys.

## 6. First tasks and topics

Add the things with deadlines:

```powershell
pm add "OS lab 3" --est 3h --due fri --course os --kind lab --first "read the handout"
pm today                    # today's plan
pm risk                     # chance each deadline slips, and when to start
```

`pm` assumes things take 1.5× your estimate until you finish a few tasks with `pm start` / `pm stop` /
`pm done`; after that it uses what it has learned about you.

For study, make a topic per exam chapter and add your notes to it:

```powershell
pm topic add paging --course os --exam 2026-12-04
pm study add ~\notes\os\paging.md --all --topic paging     # one review item per section
pm review                   # due items: bet your confidence, see the answer, grade it
```

The app's Study screen does the same with **Add items from a file**. `pm study next` tells you what to study
first. Practice problems, past papers and mock tests are in the [reference](docs/reference.md) under *Practice* and *Tests and past
papers*.

## 7. The notes site

The site in `notes-site/` shows your stats and a Planner box on your phone, and sends tasks and logged
time back. To put your copy online (free, on Cloudflare Pages), follow
[notes-site/README.md](notes-site/README.md). Then connect `pm`:

```powershell
pm set notes_url https://<project>.pages.dev
pm set notes_dir "~\my-notes\notes-site\docs"      # so review items link to their note
```

`pm login` asks for your site's user name and password, saves them in `.netrc` in your user folder and checks
that the site takes them:

```powershell
pm login https://<project>.pages.dev
pm stats --push             # prints "pushed N KB to <project>.pages.dev"
```

The daemon keeps it up to date from now on. On a laptop with `pm ui` running, the Planner box's
**Open the pm app** link opens the app.

## 8. A model (`llm_cmd`)

`llm_cmd` is the command `pm` runs when it wants a language model's help. `pm` writes the prompt to the
command's standard input and reads the reply from its standard output. `pm setup` finds Claude Code, Ollama and `llm`
by itself, tries the one you pick and saves it only when it answers.

`pm` runs it directly (not through a shell), stops it after 2 minutes, and uses it only for:

- **spot-the-error cards** (`pm spot --make 3`): the model changes one line of a note you've reviewed, and
  you find it. The model never grades; the line number decides.
- **question variants** (`pm q vary ID`): new questions like one you missed, each kept only when a second
  solve agrees.
- **drafts** you check before use: past-paper question lists (`pm paper draft`), formula templates
  (`pm template draft`), and topic and prerequisite suggestions (`pm suggest`).

Nothing else needs it. Whatever the command talks to sees parts of your notes and questions.

By hand, put the whole command in single quotes, and a path with spaces in double quotes inside them:

```powershell
pm set llm_cmd 'claude -p --tools "" --no-session-persistence --model haiku'      # Claude Code
pm set llm_cmd 'ollama run qwen2.5:7b'                                            # Ollama, stays on your machine
pm set llm_cmd '"C:\Program Files\My LLM\llm.exe" -m small'
pm llm "Reply with just the word: ok"     # should print: ok
```

If `pm set` shows the setting without the inner `"`, your PowerShell is the older 5.1, which drops them: run `pm setup`,
or set it in the app under Settings, where nothing is lost.

**Background jobs.** Commands you type use the model straight away. To also let the daemon make spot cards
and variants once an hour by itself, give it a daily budget of calls (0, the default, keeps it off):

```powershell
pm set agent_daily_calls 20
pm agent ls                 # recent jobs, then "budget: 3 of 20 calls used today"
```

Start low and check what it made (`pm suggest`, `pm q review`) before raising it. To turn the model off
again: `pm set llm_cmd ""`.

## 9. LearnHarness

[LearnHarness](https://learnharness.ai) is a separate tutor app. `pm` reads its sessions and flashcards
back as evidence for your topics, and a plugin lets the tutor ask `pm` about your topics, notes and past
papers. Install LearnHarness first, then:

```powershell
pm doctor                   # the "learnharness" line should show its data folder
pm set lh_dir "C:\path\to\LearnHarness\data"   # only if doctor didn't find it
pm lh install               # needs node; then enable "pm-bridge" in LearnHarness
                            # under Settings → Community plugins, and restart it
```

The plugin needs `pm ui` running (step 5). Start a session with `pm learn paging --copy` and paste the
message into LearnHarness; the daemon syncs the session back. `pm` never writes to LearnHarness's folder.

## 10. Backups

```powershell
pm backup                   # a dated copy in %LOCALAPPDATA%\prod-max\backups
```

It is safe while the daemon and app run (copying `pm.db` in Explorer is not). To restore, run `pm service stop`, copy a
backup over `pm.db`, delete `pm.db-wal` and `pm.db-shm` if they are there, and run `pm service start`. Keep `pm.db` itself
out of OneDrive and other synced folders, which can damage a database in use; the backups are fine there.

## 11. Join a scoreboard

Versus is a daily study contest with friends. Each player's `pm` sends one site, the hub, a card of
numbers per day (minutes studied, reviews done, quiz and test answers right, syllabus gained) and gets
everyone's cards back. No task titles or file names go into it. The [reference](docs/reference.md#versus) says how a
day is won.

You need the hub's address and a login for it from whoever runs it (step 12). You don't need a notes
site of your own.

```powershell
pm set versus_url https://<hub>.pages.dev
```

```powershell
pm login https://<hub>.pages.dev
pm versus --sync            # sends your numbers and prints the board
```

The login's user name is your name on the board. From now on the daemon (step 4) syncs once an hour.
`pm versus` prints the last board without going online, and the app's Versus screen (`v`) has
**Sync now**. If you have your own notes site (step 7), its home page shows a Versus box under the
Planner box. To stop playing: `pm set versus_url ""`.

## 12. Host a scoreboard

Your notes site from step 7 can be the hub. It needs the current `notes-site/` (the `/api/versus`
route); if you put your site online before that, push the update first.

Play yourself with the same address as `notes_url`; your saved login already covers it:

```powershell
pm set versus_url https://<project>.pages.dev
pm versus --sync
```

For each friend, in the Pages project → Settings → Variables and Secrets, add `VERSUS_USER` and
`VERSUS_PASSWORD` (type "Secret" for the password). More friends: `VERSUS_USER_2` + `VERSUS_PASSWORD_2`,
`VERSUS_USER_3` + `VERSUS_PASSWORD_3`, and so on. Then redeploy (push a commit, or retry the latest
deployment) so the site sees the new variables.

Send each friend the site's address and their login, and point them to step 11 (or
the guide for their system). A scoreboard login opens `/api/versus` and nothing else: not your
notes, your stats or your backup. A friend's user name must differ from your `SITE_USER` names. Every
`SITE_USER` login can play too, each with its own card. It is an honour system: the board shows whatever
each `pm` sends.

## Check everything

```powershell
pm doctor
pm service status
```

## Windows questions

**`pm` is not recognized.** Open a new terminal. If it still isn't, run `uv tool update-shell` and open another one. `pm` is
in `%USERPROFILE%\.local\bin`.

**"Running scripts is disabled on this system."** Use the install line exactly as written: its `-ExecutionPolicy ByPass`
covers that one run and changes no setting.

**The antivirus or SmartScreen stops it.** `uv` and `pm.exe` are small programs without a paid signature. The code they
run is in this repository.

**The update says a file is in use.** A `pm` command is still open in some window. Close it, run `pm service stop`, and
run the install line again.

**The app's address doesn't open, or `pm ui` says the port is in use.** Another program has 8321: `pm ui --port 8322`.
If nothing uses it, look at `%LOCALAPPDATA%\prod-max\logs\pm-ui.log`.

**A file isn't found by its text.** The daemon must be running, the program for its type installed (`pm doctor`), and the
file on this computer rather than only in OneDrive.

**Network drives.** `\\server\share\uni` and mapped drives work as watched folders. While one is unreachable, `pm` keeps what
it had indexed from it.

**WSL.** `pm` inside WSL follows the [Linux guide](SETUP-linux.md) and has its own separate database. Use one or the
other; opening files and nudges only work with the Windows one.

**Uninstall.** `pm service remove`, `pm app --remove`, then `uv tool uninstall prod-max`. Your data stays in `%LOCALAPPDATA%\prod-max` until you
delete that folder.
