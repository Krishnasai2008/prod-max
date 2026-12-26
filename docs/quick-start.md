# pm quick start

Your first day with `pm`, in about 15 minutes. This page has only what you need to get going. The
[usage guide](usage-guide.md) explains every feature in depth, and the [reference](reference.md) lists
every command and setting.

**About the examples:** names such as `maths`, `differentiation`, `Maths problem set 3` and
`~/notes/calculus.md` are made up. Use your own courses, topics, tasks and files in their place.

## 1. Install and check

Linux or macOS, in a terminal:

```
curl -LsSf https://raw.githubusercontent.com/Krishnasai2008/prod-max/main/install.sh | sh
```

Windows, in PowerShell:

```
powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/Krishnasai2008/prod-max/main/install.ps1 | iex"
```

It ends with a few questions about your day. Then open a new terminal and look:

```
pm doctor          # shows what is set up, and how to fix what isn't
```

## 2. Tell pm about your day

`pm setup` asks this, and can be run again. By hand:

```
pm set hours_per_day 4      # focused hours you really work, not hours awake
pm set peak 09-12           # when your brain works best
```

## 3. Add a task

```
$ pm add "Maths problem set 3" --est 2h --due +3 --course maths --kind pset --first "read question 1"
added #1, due Mon 2026-11-16
```

- `--est` is your honest guess and always carries a unit: `90m`, `2h`, `1h30m`. Don't pad it.
- `--due` takes a date (`2026-11-20`), days from today (`+3`), `today`, `tomorrow` or a weekday (`fri`).
- `--kind` is the type of work (`pset`, `lab`, `exam`…). Keep to a few kinds: `pm` learns how wrong your
  estimates are for each one.
- `--first` is a tiny first step, shown when you start.

`pm ls` lists your open tasks with their numbers.

## 4. Work on it

```
$ pm start 1
started #1 Maths problem set 3
first step: read question 1

$ pm stop "q1-2 done, next: q3"
stopped #1 after 1h50m

$ pm done 1
done #1: 1h50m logged, estimated 2h
```

- `start` and `stop` can repeat over several days; the time adds up. The note you give `stop` is shown
  the next time you start.
- `done` is what teaches `pm`: it compares the logged time with your estimate.
- Left the timer running? `pm stop --as 45m` stops it and records 45 minutes instead. Worked without
  a timer? `pm log 1 1h` adds the time, and `pm done 1` asks for it when there is none.
- Gave up on a task? `pm drop 1`. Marked the wrong one? `pm reopen 1`.

## 5. Ask pm what to do

Task 1 is finished, so add the next one first:

```
$ pm add "Physics lab report" --est 2h --due +7 --course physics --kind lab
added #2, due Fri 2026-11-20

$ pm today
Deep work (peak 09-12):
  #2 Physics lab report  ~2h21m

$ pm risk
#2  Physics lab report  due 2026-11-20  late 0%  start by 2026-11-19
overall risk 0%  start the queue by 2026-11-19
```

- `pm today` (or just `pm`) fills today's hours, earliest deadline first. The `~2h21m` is your 2h
  estimate corrected for how long things really take you: `pm` assumes 1.5 times longer at first and
  moves toward your own number with every task you finish (see it with `pm bias`).
- `pm risk` gives the chance each task is late and the last safe day to start. **overall risk** is the
  chance that any deadline slips; above about 20%, start earlier or cut something.

## 6. Study from your notes

```
$ pm topic add differentiation --course maths --exam +10
topic #1 differentiation

$ pm study add ~/notes/calculus.md --all --topic differentiation
added 2 items to differentiation

$ pm review
```

- A **topic** is a chapter with an exam date. An **item** is a flashcard that points at a section of
  your notes file; `--all` makes one per section. A section counts when its heading has no
  subheadings and at least three non-blank lines under it, so `nothing to add` means no section is
  that long yet.
- `pm review` shows each due item: say how confident you are (0–100), read the answer, then grade
  yourself `1` forgot, `2` hard, `3` good, `4` easy. `pm` picks the next date from the grade.
- `pm study next` says which topic to study when you have free time.

## 7. Open the app

```
pm app             # pm app --add puts an icon for it in your applications
```

The same tasks, timer, plan and reviews in your browser, at `http://127.0.0.1:8321`. Press `?` there
for the keys. The app and the commands share one database, so mix them freely. The
[app guide](app-guide.md) covers every screen.

## Every day

| When | Do |
|---|---|
| Morning | `pm today`, then `pm start N` |
| Pausing | `pm stop "where I left off"` |
| Finished a task | `pm done N` |
| Once a day | `pm review` and a look at `pm risk` |
| New work arrives | `pm add …` |

## Try it without touching your real data

`pm demo` opens an example term in the app and throws it away afterwards. For an empty one of your own:

```
export PM_DB=/tmp/pm-test.db          # Linux, macOS: a throwaway database for this terminal
$env:PM_DB = "$env:TEMP\pm-test.db"   # Windows PowerShell
```

## Where next

| You want | Read |
|---|---|
| Background indexing, nudges, the app as a service | the setup guide for [Linux](../SETUP-linux.md), [macOS](../SETUP-mac.md) or [Windows](../SETUP-windows.md), steps 3–5 |
| Mock tests, practice problems, the question bank | [Testing yourself](usage-guide.md#testing-yourself), [Practice](usage-guide.md#practice) |
| Mastery and overconfidence | [Studying with spaced repetition](usage-guide.md#studying-with-spaced-repetition) |
| The study contest with friends | [Versus](usage-guide.md#versus-studying-against-friends) |
| Backups and undo | [Backup and undo](usage-guide.md#backup-and-undo) |
