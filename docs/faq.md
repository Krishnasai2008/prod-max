# Common questions

**What is `pm`, in one line?** A planner on your own computer that measures how long things really take you, and uses that
to tell you which deadlines are in danger.

**Is it `pm` or prod-max?** Both. `prod-max` is the name of the project and the package; `pm` is what you type.

## Starting

**What do I do first?** Run `pm app`, add two or three real tasks with an honest guess and a due date, and press **Start** when
you work on one. That is all it needs. [The quick start](quick-start.md) takes 15 minutes.
To see it with a month of work in it first, `pm demo` opens an example.

**Can I have an icon for it?** `pm app --add` puts one in your applications menu.

**Must I track every minute?** No. Finish a task without the timer and it asks roughly how long it took; one click is enough. A task finished with roughly the right time teaches it something. Forgot the timer?
`pm log 3 1h` adds time, and **More** on a task (or `pm time 3`) corrects it.

**Why does it think everything takes longer than I say?** Until you finish 3 tasks it assumes what is true of most people:
about 1.5 times the guess. After that it goes by you.

**How do I see all the commands?** `pm help`, and `pm help add` for one of them. A typo gets a suggestion.

**There are more screens in the guides than I see.** Exam, Practice, Bugs, Versus and LearnHarness are off until you want
them: **Settings → More parts**.

## My week

**I don't work on Sundays, or I'm away next week.** Settings has hours per weekday and days off. In a terminal:
`pm set week_hours "sat 6, sun 0"` and `pm off "24 dec" "2 jan"`. The plan and the risk follow.

**A quiz every week?** `pm add "quiz" --est 30m --due fri --repeat weekly`. Finishing it adds the next one.

**Can it read my university's calendar?** Yes: **More → Import** takes an `.ics` file or its address (Moodle, Canvas, Google
Calendar and others have one). You choose which events become tasks. With an
address it can keep an eye on the calendar: deadlines that move there move here.

**Can I trust the percentages?** `pm accuracy` (or the Risk screen) shows how often it was right about your deadlines. It says so
once ten of them have passed.

## Studying

**Can I bring my Anki cards?** The words, yes: **More → Import** takes an `.apkg` or a text export. Pictures, sound and your
review history don't come along. If a deck is refused as too new, export it again with *Support older Anki versions* ticked.

**Can I just type a card?** Yes, on Study, or `pm card TOPIC "question" "answer"`.

## Phone and other computers

**Can I use it on my phone?** At home, yes: **Settings → On your phone** shows a code to scan. The phone works while it is on
the same Wi-Fi as the computer and the app is running there. For away from home there is the optional
[notes site](../notes-site/README.md), which shows your plan and stats.

**Is that safe?** It is off until you turn it on. A phone gets its own key, which can't reach your settings, files or logins. The
connection isn't encrypted, so somebody on the same Wi-Fi could read along: use it on a network you trust. Turning it off
disconnects every phone.

**Does it sync between two computers?** No. The database belongs to one computer.

## My data

**Where is it, and who can see it?** In one file on your computer (`pm doctor` shows where). There is no account, and nothing is
sent anywhere until you set up something that does ([the list](../README.md#your-data)).

**Is there a backup?** The background service makes a copy a day and keeps the last seven. `pm backup --list` shows them, and
`pm backup --restore 2026-11-30` goes back. They are on the same disk: choose a synced folder under **Settings → Backups** to
survive a broken computer.

**I finished or dropped the wrong task.** `pm undo`.

## Trouble

**Something doesn't work.** `pm doctor` says what is missing and how to fix it.

**The browser says it isn't connected.** Run `pm ui` once more: it signs this browser in, and it stays signed in.

**The phone can't open the page.** Same Wi-Fi? Guest networks often keep devices apart. Then allow Python in the computer's
firewall for private networks.

**It is still wrong.** [Tell us](https://github.com/Krishnasai2008/prod-max/issues/new/choose), with what `pm doctor` prints.
