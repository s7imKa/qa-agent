import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import watcher  # noqa: E402

JC = {"url": "https://jira.test", "api_token": "t", "project_keys": ["NEQ"]}


class TaskColumns(unittest.TestCase):
    def setUp(self):
        self.project = {"name": "p", "url": "https://p.test", "jira": JC}
        self.bot = watcher.Agent.__new__(watcher.Agent)
        self.bot.cfg = {"projects": [self.project]}
        self.bot.tg = mock.Mock()
        self.bot.await_desc = self.bot.current = self.bot.watch = None

    def test_jql_uses_given_status(self):
        with mock.patch.object(watcher, "jira_search", return_value=[]) as search:
            watcher.qa_tasks(JC, watcher.dev_status(JC))
        self.assertIn('status = "In Progress"', search.call_args[0][1])

    def test_screen_button_runs_all_of_selected_column(self):
        with mock.patch.object(watcher, "qa_tasks", return_value=[("NEQ-1", "a")]):
            _, buttons = self.bot.screen_qa("p", dev=True)
        self.assertEqual(buttons[0][0][1], "S:p")

    def test_run_all_starts_selected_tasks(self):
        with mock.patch.object(watcher, "qa_tasks", return_value=[("NEQ-1", "a"), ("NEQ-2", "b")]) as tasks, \
                mock.patch.object(self.bot, "start_qa", return_value=True) as start, \
                mock.patch.object(self.bot, "show_project"):
            self.bot.on_callback({"id": "1", "message": {"message_id": 5}, "data": "S:p"})
        self.assertEqual(tasks.call_args[0][1], "In Progress")
        start.assert_called_once_with(self.project, ["NEQ-1", "NEQ-2"], column="In Progress")


if __name__ == "__main__":
    unittest.main()
