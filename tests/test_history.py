"""Історія багів: відкриті/виправлені, позначка регресії. Запуск: .venv/bin/python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import watcher as w  # noqa: E402


def bug(i, title, **kw):
    return dict({"id": i, "severity": "minor", "title": title, "body": "- Де: https://x/ page", "shots": [], "jira": None}, **kw)


class History(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.proj = self.tmp.name
        self.reports = os.path.join(self.proj, "reports")

    def tearDown(self):
        self.tmp.cleanup()

    def run_dir(self, name, bugs):
        d = os.path.join(self.reports, name)
        os.makedirs(d)
        w.save_json(os.path.join(d, "bugs.json"), bugs)
        return d

    def test_split_open_and_fixed(self):
        self.run_dir("2026-12-01_1000_a", [
            bug("BUG-001", "Відкритий баг"),
            bug("BUG-002", "Закритий у Jira", jira="UNOC-1"),
            bug("BUG-003", "Не відтворився", gone=True),
            bug("BUG-004", "Перевірка fixed", retest={"status": "fixed"}),
            bug("BUG-005", "Не баг", not_bug=True),
            bug("BUG-006", "Jira ще в роботі", jira="UNOC-2"),
        ])
        opened, fixed = w.bug_history(self.proj, {"UNOC-1": "Done"})
        self.assertEqual([b["id"] for b in opened], ["BUG-001", "BUG-006"])
        self.assertEqual([b["id"] for b in fixed], ["BUG-002", "BUG-003", "BUG-004"])
        self.assertEqual(fixed[0]["fixed"], "Jira: Done")

    def test_newer_repeat_hides_older(self):
        self.run_dir("2026-12-01_1000_a", [bug("BUG-001", "Старий")])
        self.run_dir("2026-12-02_1000_b", [bug("BUG-001", "Старий", prev="2026-12-01_1000_a/BUG-001", jira="UNOC-1")])
        opened, fixed = w.bug_history(self.proj, {"UNOC-1": "QA"})
        self.assertEqual(opened, [])
        self.assertEqual([b["ref"] for b in fixed], ["2026-12-02_1000_b/BUG-001"])

    def test_history_keys(self):
        self.run_dir("2026-12-01_1000_a", [bug("BUG-001", "a", jira="UNOC-1"), bug("BUG-002", "b")])
        self.assertEqual(w.history_keys(self.proj), ["UNOC-1"])

    def test_prompt_lists_fixed(self):
        _, fixed = w.bug_history(self.proj)
        self.assertEqual(w.history_prompt([], []), "")
        self.run_dir("2026-12-01_1000_a", [bug("BUG-001", "Виправлений", gone=True)])
        _, fixed = w.bug_history(self.proj)
        text = w.history_prompt([], fixed)
        self.assertIn("Уже виправлені", text)
        self.assertIn("2026-12-01_1000_a/BUG-001 | Виправлений | не відтворився", text)
        self.assertNotIn("Відомі відкриті", text)

    def write_report(self, name, body):
        d = os.path.join(self.reports, name)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, "report.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(body)
        return path

    def test_record_marks_regression_by_ref(self):
        self.run_dir("2026-12-01_1000_a", [bug("BUG-001", "Кнопка падає", jira="UNOC-1")])
        known, fixed = w.bug_history(self.proj, {"UNOC-1": "Done"})
        report = self.write_report("2026-12-02_1000_b", "## Баги\n### BUG-001 [minor] Інша назва\n"
                                   "- Регресія: 2026-12-01_1000_a/BUG-001\n- Де: x\n## Тест-кейси\n")
        res = w.record_bugs(report, "", known, fixed)
        saved = w.load_json(os.path.join(os.path.dirname(report), "bugs.json"))
        self.assertEqual(res, {"new": 0, "repeat": 1, "gone": 0})
        self.assertTrue(saved[0]["regression"])
        self.assertEqual(saved[0]["jira"], "UNOC-1")

    def test_record_similar_title_to_fixed_is_regression(self):
        self.run_dir("2026-12-01_1000_a", [bug("BUG-001", "Кнопка «Зберегти» падає з TypeError", gone=True)])
        known, fixed = w.bug_history(self.proj)
        report = self.write_report("2026-12-02_1000_b", "### BUG-001 [minor] Кнопка «Зберегти» падає з TypeError\n- Де: x\n")
        w.record_bugs(report, "", known, fixed)
        saved = w.load_json(os.path.join(os.path.dirname(report), "bugs.json"))
        self.assertTrue(saved[0]["regression"])

    def test_record_open_repeat_not_regression(self):
        self.run_dir("2026-12-01_1000_a", [bug("BUG-001", "Кнопка падає")])
        known, fixed = w.bug_history(self.proj)
        report = self.write_report("2026-12-02_1000_b", "### BUG-001 [minor] Кнопка падає\n- Раніше: 2026-12-01_1000_a/BUG-001\n")
        w.record_bugs(report, "", known, fixed)
        saved = w.load_json(os.path.join(os.path.dirname(report), "bugs.json"))
        self.assertEqual(saved[0]["prev"], "2026-12-01_1000_a/BUG-001")
        self.assertNotIn("regression", saved[0])


class JiraFixed(unittest.TestCase):
    def issue(self, key, name, cat):
        return {"key": key, "fields": {"status": {"name": name, "statusCategory": {"key": cat}}}}

    def test_done_and_qa_count_as_fixed(self):
        found = [self.issue("U-1", "Done", "done"), self.issue("U-2", "QA", "indeterminate"),
                 self.issue("U-3", "Development", "indeterminate")]
        with mock.patch.object(w.jira, "resolve", return_value={"url": "x"}), \
                mock.patch.object(w, "jira_search", return_value=found) as search:
            self.assertEqual(w.jira_fixed({}, {}, ["U-1", "U-2", "U-3", None]), {"U-1": "Done", "U-2": "QA"})
            self.assertIn("key in (U-1,U-2,U-3)", search.call_args[0][1])

    def test_jira_error_gives_empty(self):
        with mock.patch.object(w.jira, "resolve", return_value={"url": "x"}), \
                mock.patch.object(w, "jira_search", side_effect=OSError("down")), mock.patch.object(w, "log"):
            self.assertEqual(w.jira_fixed({}, {}, ["U-1"]), {})


if __name__ == "__main__":
    unittest.main()
