# Changelog

The installers give you the newest version here. A database that a newer version has upgraded can't be opened by an older
one: `pm` keeps a copy from before each upgrade next to it (`pm.db.v15.bak`, say).

## 0.18.0

**New**

- One-line installers for Linux, macOS and Windows, with a guided `pm setup`, and `pm doctor` for when something is off.
- Windows support.
- `pm time ID`, and **More** on a task in the app, list the time on a task and let you correct or remove it. A forgotten
  timer is asked about, and never teaches `pm` anything until you say how long it really was.
- Search, course filter and order on the Tasks screen. Rows are short on phones.

**Safer**

- The app asks for a key that only your account can read, so other accounts on the same computer can't open it. Your
  browser gets it when `pm ui` opens the page; a bookmark works from then on.
- The notes site's guide makes a *private* copy of the repo (forks of public repos are public), and `pm doctor` warns
  when your notes folder is in a public one.
- Installers install releases, not the newest code.

**Better forecasts**

- The simulation behind `pm risk` was redone: one bad week makes everything late together, tasks that already overran are
  expected to take longer still, and today's remaining hours count.
- `BEHIND` now means "more likely late than not". While you have fewer than 3 finished tasks, `pm` says its numbers are
  about people in general.
- The same forecast twice gives the same numbers.

## 0.17.0

The first release.
