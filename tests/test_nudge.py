import io
import json
import unittest
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta
from unittest import mock

from pm.db import connect, get_setting
from pm.nudge import due, send
from pm.risk import TaskRisk
from pm.tasks import Task, add_task, start

NOW = datetime(2026, 11, 9, 10, 0)
DUE = date(2026, 11, 12)


def os_lab(ident=3):
    return Task(ident, "OS lab 3", None, "lab", 120, DUE, "deep", None, None, 0, False)


class TestDue(unittest.TestCase):
    def setUp(self):
        self.c = connect(":memory:")

    def tearDown(self):
        self.c.close()

    def test_one_nudge_per_task_per_day(self):
        messages = due(self.c, NOW, [os_lab()], [TaskRisk(3, 0.42, NOW.date(), False)])
        self.assertEqual(messages, ["start #3 OS lab 3 today: 42% late risk, due 2026-11-12"])
        self.assertEqual(due(self.c, NOW, [os_lab()], [TaskRisk(3, 0.42, NOW.date(), False)]), [])
        tomorrow = NOW + timedelta(days=1)
        self.assertEqual(len(due(self.c, tomorrow, [os_lab()],
                                 [TaskRisk(3, 0.42, tomorrow.date(), False)])), 1)

    def test_worked_on_today_is_silent(self):
        task_id = add_task(self.c, "OS lab 3", 120, now=NOW, due=DUE, kind="lab")
        start(self.c, task_id, NOW)
        self.assertEqual(due(self.c, NOW, [os_lab(task_id)],
                             [TaskRisk(task_id, 0.42, NOW.date(), False)]), [])

    def test_a_forgotten_timer_is_asked_about_instead_of_its_task(self):
        task_id = add_task(self.c, "OS lab 3", 120, now=NOW, due=DUE, kind="lab")
        start(self.c, task_id, NOW - timedelta(hours=12))
        self.assertEqual(due(self.c, NOW, [os_lab(task_id)],
                             [TaskRisk(task_id, 0.42, NOW.date(), False)]),
                         ["the timer on #1 has run 12h: still working on it?"])
        self.assertEqual(due(self.c, NOW, [], []), [])  # asked once per timer

    def test_a_timer_of_a_normal_length_is_silent(self):
        start(self.c, add_task(self.c, "OS lab 3", 120, now=NOW), NOW - timedelta(hours=3))
        self.assertEqual(due(self.c, NOW, [], []), [])

    def test_start_by_tomorrow_is_silent(self):
        self.assertEqual(due(self.c, NOW, [os_lab()],
                             [TaskRisk(3, 0.42, NOW.date() + timedelta(days=1), False)]), [])

    def test_outside_nudge_hours(self):
        late = NOW.replace(hour=23)
        self.assertEqual(due(self.c, late, [os_lab()],
                             [TaskRisk(3, 0.42, late.date(), False)]), [])

    def test_behind_wording(self):
        messages = due(self.c, NOW, [os_lab()], [TaskRisk(3, 0.42, NOW.date(), True)])
        self.assertEqual(messages, ["behind on #3 OS lab 3: 42% late risk, due 2026-11-12"])

    def test_records_the_day_as_json(self):
        due(self.c, NOW, [os_lab()], [TaskRisk(3, 0.42, NOW.date(), False)])
        self.assertEqual(json.loads(get_setting(self.c, "nudged", "{}")), {"3": "2026-11-09"})


class TestSend(unittest.TestCase):
    def test_missing_notify_send_only_logs(self):
        out = io.StringIO()
        with mock.patch("pm.system.shutil.which", return_value=None), \
                mock.patch("pm.system.subprocess.run") as run, redirect_stdout(out):
            send(["hello"])
        run.assert_not_called()
        self.assertEqual(out.getvalue(), "nudge: hello\n")

    @mock.patch("sys.platform", "linux")
    def test_notify_send_arguments(self):
        with mock.patch("pm.system.shutil.which", return_value="/usr/bin/notify-send"), \
                mock.patch("pm.system.subprocess.run") as run, redirect_stdout(io.StringIO()):
            send(["hello"])
        self.assertEqual(run.call_args.args, (["/usr/bin/notify-send", "-a", "pm", "pm", "hello"],))

    def test_a_mac_notifies_with_the_message_as_an_argument(self):
        message = 'x" & do shell script "id'
        with mock.patch("sys.platform", "darwin"), \
                mock.patch("pm.system.shutil.which", return_value="/usr/bin/osascript") as which, \
                mock.patch("pm.system.subprocess.run") as run, redirect_stdout(io.StringIO()):
            send([message])
        which.assert_called_once_with("osascript")
        argv = run.call_args.args[0]
        self.assertEqual(argv[0], "/usr/bin/osascript")
        self.assertEqual(argv[-1], message)
        self.assertFalse(any(message in part for part in argv[:-1]))

    def test_subprocess_failure_is_ignored(self):
        out = io.StringIO()
        with mock.patch("pm.system.shutil.which", return_value="/usr/bin/notify-send"), \
                mock.patch("pm.system.subprocess.run", side_effect=OSError("no display")), \
                redirect_stdout(out):
            send(["hello"])
        self.assertEqual(out.getvalue(), "nudge: hello\n")
