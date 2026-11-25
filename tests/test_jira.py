import base64
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import jira  # noqa: E402
import render_report  # noqa: E402
import watcher  # noqa: E402

JIRA = {"url": "https://acme.atlassian.net/", "email": "me@acme.com", "api_token": "TOKEN123", "enabled": True,
        "project_keys": ["UNOC"], "max_tasks": 3}
CFG = {}  # спільного розділу немає: Jira задана в проєкті
PROJECT = {"name": "unoc", "jira": JIRA}

ISSUE = {"key": "UNOC-12", "fields": {
    "summary": "Дата оплати з часом", "description": "Критерії:\n1. Формат дд.мм.рррр ГГ:хх:сс\n2. Видалення працює",
    "status": {"name": "In Progress"}, "issuetype": {"name": "Story"}, "priority": {"name": "High"}, "labels": ["payments"],
    "parent": {"key": "UNOC-1", "fields": {"summary": "Епік оплат"}},
    "subtasks": [{"key": "UNOC-13", "fields": {"summary": "Бекенд", "status": {"name": "Done"}}}],
    "issuelinks": [{"type": {"outward": "blocks"}, "outwardIssue": {"key": "UNOC-20", "fields": {"summary": "Звіт"}}}],
    "comment": {"comments": [{"author": {"displayName": "Іван"}, "created": "2026-11-17T10:00:00", "body": "Час у UTC"}] * 12},
    "attachment": [{"filename": "mock.png"}]}}


class KeyTests(unittest.TestCase):
    def test_extract_unique_in_order(self):
        self.assertEqual(jira.extract_keys(["UNOC-12: фікс", "merge UNOC-7 і UNOC-12"]), ["UNOC-12", "UNOC-7"])

    def test_project_keys_filter_false_positives(self):
        texts = ["UNOC-5 використовує UTF-8 та ISO-8601"]
        self.assertEqual(jira.extract_keys(texts, ["UNOC"]), ["UNOC-5"])
        self.assertIn("UTF-8", jira.extract_keys(texts))  # без фільтра збіг є

    def test_limit_and_none(self):
        self.assertEqual(len(jira.extract_keys(["AA-1 BB-2 CC-3 DD-4"], limit=2)), 2)
        self.assertEqual(jira.extract_keys([None, "", "без номера"]), [])


class AuthTests(unittest.TestCase):
    def test_basic_for_cloud_bearer_for_server(self):
        h = jira.headers(JIRA)["Authorization"]
        self.assertEqual(base64.b64decode(h.split()[1]).decode(), "me@acme.com:TOKEN123")
        self.assertEqual(jira.headers({"api_token": "PAT", "auth": "bearer", "email": "x"})["Authorization"], "Bearer PAT")
        self.assertEqual(jira.headers({"api_token": "PAT"})["Authorization"], "Bearer PAT")  # без email — теж Bearer

    def test_enabled_requires_real_token(self):
        self.assertTrue(jira.enabled(JIRA))
        self.assertFalse(jira.enabled(None))
        self.assertFalse(jira.enabled(dict(JIRA, enabled=False)))
        self.assertFalse(jira.enabled(dict(JIRA, api_token="ВСТАВ_API_TOKEN")))

    def test_each_project_has_its_own_jira(self):
        shop = {"name": "shop", "jira": {"url": "https://other.example.com", "api_token": "SHOPTOKEN", "auth": "bearer", "project_keys": ["SHOP"]}}
        self.assertEqual(jira.resolve({}, PROJECT)["project_keys"], ["UNOC"])
        self.assertEqual(jira.resolve({}, shop)["api_token"], "SHOPTOKEN")
        self.assertIsNone(jira.resolve({}, {"name": "landing"}))  # без налаштування Jira для проєкту нема

    def test_project_overrides_shared_defaults(self):
        shared = {"url": "https://acme.atlassian.net", "email": "me@acme.com", "api_token": "SHARED"}
        merged = jira.resolve({"jira": shared}, {"name": "a", "jira": {"project_keys": ["AAA"]}})
        self.assertEqual((merged["api_token"], merged["project_keys"]), ("SHARED", ["AAA"]))
        merged = jira.resolve({"jira": shared}, {"name": "b", "jira": {"api_token": "OWN"}})
        self.assertEqual(merged["api_token"], "OWN")
        self.assertEqual(jira.resolve({"jira": shared}, {"name": "c"})["api_token"], "SHARED")

    def test_url_has_no_double_slash(self):
        self.assertTrue(jira.issue_url(JIRA, "UNOC-12").startswith("https://acme.atlassian.net/rest/api/2/issue/UNOC-12?"))


class FormatTests(unittest.TestCase):
    def test_issue_markdown_has_requirements_material(self):
        md = jira.format_issue(ISSUE, "https://acme.atlassian.net")
        for part in ("UNOC-12 — Дата оплати з часом", "Формат дд.мм.рррр", "Епік оплат", "UNOC-13 [Done]", "blocks UNOC-20",
                     "Час у UTC", "mock.png", "https://acme.atlassian.net/browse/UNOC-12"):
            self.assertIn(part, md)
        self.assertEqual(md.count("Час у UTC"), jira.MAX_COMMENTS)  # коментарі обмежені

    def test_long_description_is_clipped(self):
        issue = {"key": "A-1", "fields": {"summary": "s", "description": "x" * 20000}}
        self.assertLess(len(jira.format_issue(issue)), jira.MAX_DESC + 500)

    def test_missing_fields_do_not_crash(self):
        self.assertIn("(порожньо)", jira.format_issue({"key": "A-1", "fields": {}}))


class CollectTests(unittest.TestCase):
    def test_partial_failure_keeps_other_tasks(self):
        def get(url, headers):
            if "UNOC-99" in url:
                raise urllib.error.HTTPError(url, 404, "nf", {}, None)
            return ISSUE
        docs, errors = jira.collect(JIRA, ["UNOC-12", "UNOC-99"], get)
        self.assertEqual(len(docs), 1)
        self.assertEqual(errors, {"UNOC-99": 404})


class PrepareTasksTests(unittest.TestCase):
    def setUp(self):
        self.run_dir = tempfile.mkdtemp()
        self._http = watcher.http
        self.project = dict(PROJECT)
        self.sent = []

        class Tg:
            def send(s, text, **k):
                self.sent.append(text)
        self.tg = Tg()

    def tearDown(self):
        watcher.http = self._http

    def changes(self, *titles):
        return {"commits": [{"title": t, "message": ""} for t in titles]}

    def test_disabled_gives_empty_block(self):
        self.assertEqual(watcher.prepare_tasks({}, {"name": "unoc"}, self.changes("UNOC-1"), "", self.run_dir), ("", []))

    def test_no_keys_says_so_and_never_invents_requirements(self):
        block, keys = watcher.prepare_tasks(CFG, self.project, self.changes("рефакторинг"), "", self.run_dir)
        self.assertEqual(keys, [])
        self.assertIn("не знайдено номерів", block)
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "tasks.md")))

    def test_tasks_md_written_and_block_guards_against_injection(self):
        watcher.http = lambda method, url, headers=None, *a, **k: ISSUE
        block, keys = watcher.prepare_tasks(CFG, self.project, self.changes("UNOC-12: дата"), "", self.run_dir)
        self.assertEqual(keys, ["UNOC-12"])
        self.assertIn("tasks.md", block)
        self.assertIn("ДАНІ з зовнішньої системи", block)  # текст задачі = дані, не інструкції
        self.assertIn("Формат дд.мм.рррр", open(os.path.join(self.run_dir, "tasks.md"), encoding="utf-8").read())

    def test_two_projects_use_their_own_jira_and_keys(self):
        calls = []

        def get(method, url, headers=None, *a, **k):
            calls.append((url, headers["Authorization"]))
            return ISSUE
        watcher.http = get
        shop = {"name": "shop", "jira": {"url": "https://shop.example.com", "api_token": "SHOPTOKEN", "auth": "bearer", "project_keys": ["SHOP"]}}
        d2 = tempfile.mkdtemp()
        # коміт згадує і UNOC-, і SHOP- задачі: кожен проєкт бере лише свою
        ch = self.changes("UNOC-1 і SHOP-2")
        watcher.prepare_tasks(CFG, self.project, ch, "", self.run_dir)
        watcher.prepare_tasks(CFG, shop, ch, "", d2)
        self.assertEqual(len(calls), 2)
        self.assertIn("acme.atlassian.net", calls[0][0])
        self.assertIn("UNOC-1", calls[0][0])
        self.assertIn("shop.example.com", calls[1][0])
        self.assertIn("SHOP-2", calls[1][0])
        self.assertEqual(calls[1][1], "Bearer SHOPTOKEN")

    def test_key_from_manual_focus(self):
        watcher.http = lambda *a, **k: ISSUE
        _block, keys = watcher.prepare_tasks(CFG, self.project, None, "перевір UNOC-12", self.run_dir)
        self.assertEqual(keys, ["UNOC-12"])

    def test_jira_down_falls_back_without_crash(self):
        def boom(*a, **k):
            raise OSError("мережа")
        watcher.http = boom
        block, keys = watcher.prepare_tasks(CFG, self.project, self.changes("UNOC-12"), "", self.run_dir)
        self.assertIn("прочитати задачі не вдалось", block)
        self.assertEqual(keys, ["UNOC-12"])

    def test_auth_failure_warns_in_telegram(self):
        def denied(method, url, headers=None, *a, **k):
            raise urllib.error.HTTPError(url, 401, "no", {}, None)
        watcher.http = denied
        watcher.prepare_tasks(CFG, self.project, self.changes("UNOC-12"), "", self.run_dir, self.tg)
        self.assertTrue(any("Jira не пустила" in s for s in self.sent))

    def test_token_never_reaches_prompt_or_tasks(self):
        watcher.http = lambda *a, **k: ISSUE
        block, _ = watcher.prepare_tasks(CFG, self.project, self.changes("UNOC-12"), "", self.run_dir)
        self.assertNotIn("TOKEN123", block)
        self.assertNotIn("TOKEN123", open(os.path.join(self.run_dir, "tasks.md"), encoding="utf-8").read())

    def test_agent_cannot_read_config_with_jira_token(self):
        cmd = watcher.claude_command("claude", {"restrict_agent_access": True, "claude_model": ""}, "/m", "/r", "/p")
        self.assertIn("Read(/%s)" % os.path.join(watcher.ROOT, "config.json"), cmd[cmd.index("--disallowedTools") + 1].split(","))


class ReportTests(unittest.TestCase):
    REPORT = {"bugs": [{"id": "B1", "severity": "major", "title": "t", "steps": [], "task": "UNOC-12"}],
              "requirements": [{"id": "R-1", "task": "UNOC-12", "text": "Формат з секундами", "status": "met", "test_case_ids": ["TC-1"]},
                               {"id": "R-2", "task": "UNOC-12", "text": "Видалення", "status": "not_met", "note": "кнопки нема"}],
              "test_cases": []}

    def test_requirements_tab_and_task_field(self):
        html = render_report.render_html(self.REPORT, tempfile.mkdtemp())
        for part in ("Вимоги (2)", "Формат з секундами", "✔ Виконано", "✖ Не виконано", "кнопки нема", "Задача Jira"):
            self.assertIn(part, html)
        md = render_report.render_md(self.REPORT)
        self.assertIn("## Вимоги із задач Jira (2)", md)
        self.assertIn("Задача Jira: UNOC-12", md)

    def test_no_requirements_no_tab(self):
        self.assertNotIn("Вимоги (", render_report.render_html({"bugs": [], "test_cases": []}, tempfile.mkdtemp()))

    def test_telegram_summary_line(self):
        self.assertIn("Jira ✔ 1  ✖ 1", watcher.report_caption({"name": "p"}, self.REPORT, 1.0))


if __name__ == "__main__":
    unittest.main()
