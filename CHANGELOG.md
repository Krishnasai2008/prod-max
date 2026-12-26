# Changelog

The installers give you the newest version here. A database that a newer version has upgraded can't be opened by an older
one: `pm` keeps a copy from before each upgrade next to it (`pm.db.v15.bak`, say).

## 0.18.0

**New**

- One-line installers for Linux, macOS and Windows, with a guided `pm setup`, and `pm doctor` for when something is off.
- Windows support.
- `pm time ID`, and **More** on a task in the app, list the time on a task and let you correct or remove it. A forgotten
  timer is asked about, and never teaches `pm` anything until you say how long it really was.
- Hours that differ per weekday, and days off (`pm off`, Settings): the plan, the risk and the start dates follow them.
- Finishing a task without the timer asks roughly how long it took, so `pm` learns from it all the same.
- Less typing: `pm add read chapter 1 90m`, `pm start` for the first task in the plan, `pm done` for the running one.
- Repeating tasks: `--repeat weekly`, or **repeats** in the app. Finishing one adds the next.
- Import, in the More menu: deadlines and days off from a calendar (`pm calendar`), cards from Anki (`pm import`), and files by
  choosing or dropping them. Cards can also be typed (`pm card`, or on Study).
- `pm` on your phone, on the same Wi-Fi: `pm phone`, or Settings. Off until you turn it on.
- Follow a calendar's address: a deadline that moves there moves here, new events wait for you or become tasks. Your own
  deadlines go the other way as an `.ics` file.
- `pm week`, and Week in the app: what got done and what slipped, and whether the coming days fit.
- `pm app` opens the app, starting it when needed, and `pm app --add` puts an icon in your applications,
  and `pm app --stop` stops it.
- `pm demo`, or **look around in an example**: a made-up term to try things in, apart from your own data. First steps on Today.
- `pm report`: how you use `pm` in a few numbers without names, to paste into feedback. Nothing is sent.
- A copy of the database every day, the last seven kept; `pm backup --list` and `pm backup --restore DAY`.
- `pm help` in groups, `pm undo`, suggestions for typos, other words for commands (`pm delete`, `pm list`), and dates like
  `31 dec`, `31/12` and `yesterday`.
- Search, course filter and order on the Tasks screen. Rows are short on phones.

**Safer**

- The app asks for a key that only your account can read, so other accounts on the same computer can't open it. Your
  browser gets it when `pm ui` opens the page; a bookmark works from then on.
- The notes site's guide makes a *private* copy of the repo (forks of public repos are public), and `pm doctor` warns
  when your notes folder is in a public one.
- Installers install releases, not the newest code.

**Calmer**

- Exam, Practice, Bugs, Versus and LearnHarness stay out of the menu and off Today until you use them or turn them on in Settings.
- What you typed but didn't send survives a visit to another screen. "Crunch" is now called overall risk.
- Better contrast, keyboard access and screen reader names, in the app and on the notes site.

**Better forecasts**

- The simulation behind `pm risk` was redone: one bad week makes everything late together, tasks that already overran are
  expected to take longer still, and today's remaining hours count.
- `BEHIND` now means "more likely late than not". While you have fewer than 3 finished tasks, `pm` says its numbers are
  about people in general.
- `pm accuracy`, and the Risk screen: `pm` keeps its forecasts and shows how many deadlines slipped against how many it
  expected, and whether its corrected estimates beat yours.
- The same forecast twice gives the same numbers.

## 0.17.0

The first release.
