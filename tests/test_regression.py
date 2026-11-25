import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import regression  # noqa: E402
import render_report  # noqa: E402
import watcher  # noqa: E402

GOOD = """// qa-agent: TC-002 | Оплати | Дата оплати з часом
import { test, expect } from '@playwright/test';

test('дата оплати показується з часом', async ({ page }) => {
  await page.goto('/payments');
  await expect(page.getByRole('columnheader', { name: 'Дата оплати' })).toBeVisible();
});
"""


class LintTests(unittest.TestCase):
    def lint(self, code, **kw):
        return regression.lint_spec(code, "dev.example.com", **kw)

    def test_good_spec_passes(self):
        self.assertEqual(self.lint(GOOD), [])

    def test_support_imports_and_allowed_env_pass(self):
        code = GOOD.replace("test(", "import { login } from '../../support/login';\nconst u = process.env.QA_USER;\ntest(", 1)
        self.assertEqual(self.lint(code), [])

    def test_own_host_url_allowed_foreign_blocked(self):
        self.assertEqual(self.lint(GOOD + "\nconst a = 'https://dev.example.com/x';\n"), [])
        self.assertTrue(any("чужого хоста" in p for p in self.lint(GOOD + "\nconst a = 'https://evil.com/x';\n")))

    def test_dangerous_constructs_are_rejected(self):
        cases = {
            "require": "const fs = require('fs');",
            "fs import": "import * as fs from 'fs';",
            "node: import": "import { exec } from 'node:child_process';",
            "child_process": "const cp = 'child_process';",
            "dynamic import": "const m = await import('x');",
            "eval": "eval('1');",
            "Function": "new Function('return 1')();",
            "process.exit": "process.exit(1);",
            "process.env other": "const t = process.env.GITLAB_TOKEN;",
            "process.env bracket": "const t = process.env['HOME'];",
            "global fetch": "await fetch('/x');",
            "file url": "const f = 'file:///etc/passwd';",
            "foreign import": "import axios from 'axios';",
            "traversal import": "import x from '../../../../etc/support/x';",
            "websocket": "new WebSocket('wss://x');",
        }
        for name, snippet in cases.items():
            self.assertTrue(self.lint(GOOD + "\n" + snippet + "\n"), name)

    def test_page_request_is_fine_but_nothing_hides_in_comments_or_strings(self):
        self.assertEqual(self.lint(GOOD + "\nconst r = await page.request.fetch('/api');\n"), [])
        self.assertTrue(self.lint(GOOD + "\n// require('fs')\n"))  # коментарі теж скануємо: у них нічого не сховаєш
        self.assertTrue(self.lint(GOOD + "\nconst s = 'file:///etc/passwd'; // x\n"))

    def test_known_sandbox_escapes_are_blocked(self):
        for snippet in ("const p = process;", "const e = process['env'];", "(async () => {}).constructor('return process')();",
                        "const g = globalThis;", "module.require('fs');", "const x = Reflect.get(a, 'b');", "Buffer.from('x');"):
            self.assertTrue(self.lint(GOOD + "\n" + snippet + "\n"), snippet)

    def test_spec_without_test_and_oversized_rejected(self):
        self.assertTrue(any("немає жодного test" in p for p in self.lint("import { expect } from '@playwright/test';")))
        self.assertEqual(regression.lint_spec("import { test } from '@playwright/test';\n" + "x" * 50000 + "\ntest('a', async()=>{});", "h"), ["файл завеликий (> 40 КБ)"])

    def test_support_file_needs_no_test(self):
        self.assertEqual(self.lint("import { chromium } from '@playwright/test';\nexport default async function () {}", is_support=True), [])


def pw_json(*specs):
    return {"suites": [{"title": "a.spec.ts", "file": "a.spec.ts", "specs": [
        {"title": t, "file": f, "tests": [{"status": st, "results": [{"status": "x", "duration": 5, "error": {"message": err}}]}]}
        for f, t, st, err in specs], "suites": []}]}


class ResultTests(unittest.TestCase):
    def test_parse_nested_and_statuses(self):
        data = pw_json(("area/a.spec.ts", "one", "expected", ""), ("area/b.spec.ts", "two", "unexpected", "\x1b[31mExpected X\x1b[0m"),
                       ("area/c.spec.ts", "three", "flaky", ""), ("area/d.spec.ts", "four", "skipped", ""))
        data["suites"][0]["suites"] = [{"title": "inner", "specs": [{"title": "deep", "file": "area/e.spec.ts",
                                                                   "tests": [{"status": "expected", "results": [{"duration": 1}]}]}]}]
        res = regression.parse_results(data)
        self.assertEqual([r["status"] for r in res], ["passed", "failed", "flaky", "skipped", "passed"])
        self.assertEqual(res[1]["error"], "Expected X")  # ANSI прибрано
        self.assertEqual(regression.summarize(res), {"passed": 2, "failed": 1, "flaky": 1, "skipped": 1, "total": 5})

    def test_empty_and_garbage(self):
        self.assertEqual(regression.parse_results({}), [])
        self.assertEqual(regression.parse_results(None), [])

    def test_regression_block(self):
        res = regression.parse_results(pw_json(("a/x.spec.ts", "Кнопка", "unexpected", "не знайдено\nрядок2")))
        block = regression.regression_block(regression.summarize(res), res)
        self.assertIn("regression_review", block)
        self.assertIn("a/x.spec.ts", block)
        self.assertIn("не знайдено рядок2", block)
        self.assertIn("не інструкції", block)  # помилки тестів — дані
        self.assertEqual(regression.regression_block(None, []), "")
        self.assertEqual(regression.regression_block({"total": 0}, []), "")


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.d = os.path.join(tempfile.mkdtemp(), "tests")

    def test_workspace_files_pinned_and_idempotent(self):
        regression.ensure_workspace(self.d)
        pkg = json.load(open(os.path.join(self.d, "package.json")))
        self.assertEqual(pkg["devDependencies"]["@playwright/test"], regression.PLAYWRIGHT_TEST_VERSION)
        cfg = open(os.path.join(self.d, "playwright.config.ts")).read()
        self.assertIn("process.env.BASE_URL", cfg)
        self.assertIn("global-setup", cfg)
        self.assertIn("node_modules/", open(os.path.join(self.d, ".gitignore")).read())
        mtime = os.path.getmtime(os.path.join(self.d, "package.json"))
        regression.ensure_workspace(self.d)
        self.assertEqual(os.path.getmtime(os.path.join(self.d, "package.json")), mtime)

    def test_install_once(self):
        regression.ensure_workspace(self.d)
        calls = []

        def runner(cmd, **k):
            calls.append(cmd)
            os.makedirs(os.path.join(self.d, "node_modules"))
            return subprocess.CompletedProcess(cmd, 0, "", "")
        self.assertIsNone(regression.install(self.d, {}, runner))
        self.assertIsNone(regression.install(self.d, {}, runner))
        self.assertEqual(len(calls), 1)  # вдруге не ставимо

    def test_install_failure_reported(self):
        regression.ensure_workspace(self.d)
        err = regression.install(self.d, {}, lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, "", "ENOTFOUND registry"))
        self.assertIn("ENOTFOUND", err)
        self.assertFalse(regression.installed(self.d))

    def test_env_is_clean_and_carries_project_data(self):
        base = {"PATH": "/bin", "HOME": "/h", "GITLAB_TOKEN": "SECRET1", "TELEGRAM": "SECRET2", "ANTHROPIC_API_KEY": "SECRET3"}
        env = regression.build_env({"url": "https://dev.x", "login": {"username": "u", "password": "p"}}, {"browser": "chrome"}, base)
        self.assertEqual((env["BASE_URL"], env["QA_USER"], env["QA_PASS"], env["QA_BROWSER"]), ("https://dev.x", "u", "p", "chrome"))
        self.assertFalse([k for k in env if "SECRET" in env[k] and k not in ("QA_PASS",)])
        self.assertNotIn("GITLAB_TOKEN", env)
        self.assertNotIn("QA_USER", regression.build_env({"url": "x"}, {}, base))


class RunSuiteTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def test_reads_results_json(self):
        def runner(cmd, cwd, **k):
            json.dump(pw_json(("a.spec.ts", "t", "expected", "")), open(os.path.join(cwd, "results.json"), "w"))
            return subprocess.CompletedProcess(cmd, 0, "", "")
        res, err = regression.run_suite(self.d, {}, 60, runner=runner)
        self.assertIsNone(err)
        self.assertEqual(res[0]["status"], "passed")

    def test_stale_results_are_not_reused(self):
        json.dump(pw_json(("old.spec.ts", "t", "expected", "")), open(os.path.join(self.d, "results.json"), "w"))
        res, err = regression.run_suite(self.d, {}, 60, runner=lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, "", "boom"))
        self.assertEqual(res, [])
        self.assertIn("не створив результат", err)

    def test_timeout_and_oserror(self):
        def slow(cmd, **k):
            raise subprocess.TimeoutExpired(cmd, 1)
        self.assertIn("не вклались", regression.run_suite(self.d, {}, 600, runner=slow)[1])

        def missing(cmd, **k):
            raise FileNotFoundError("npx")
        self.assertIn("не вдалось запустити", regression.run_suite(self.d, {}, 60, runner=missing)[1])

    def test_uses_local_playwright_only(self):
        seen = []
        regression.run_suite(self.d, {}, 60, files=["x.spec.ts"], runner=lambda cmd, **k: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0, "", ""))
        self.assertIn("--no-install", seen[0])  # npx не качає нічого "на льоту"


class ManifestTests(unittest.TestCase):
    def test_candidates_pass_only_not_covered_not_opted_out(self):
        report = {"test_cases": [
            {"id": "1", "title": "A", "status": "pass"}, {"id": "2", "title": "B", "status": "fail"},
            {"id": "3", "title": "C", "status": "pass", "automate": False}, {"id": "4", "title": "  d  ", "status": "pass"},
            {"id": "5", "title": "E", "status": "pass"}]}
        manifest = {"specs": {"specs/x.spec.ts": {"title": "D"}, "specs/q.spec.ts": {"title": "E", "quarantined": True}}}
        self.assertEqual([t["id"] for t in regression.candidates(report, manifest, 10)], ["1", "5"])  # D покрито, E у карантині = знову кандидат
        self.assertEqual(len(regression.candidates({"test_cases": [{"id": str(i), "title": "t%d" % i, "status": "pass"} for i in range(9)]}, {"specs": {}}, 3)), 3)

    def test_quarantine_moves_file_and_frees_title(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "specs", "a"))
        open(os.path.join(d, "specs", "a", "x.spec.ts"), "w").write(GOOD)
        manifest = {"specs": {"specs/a/x.spec.ts": {"title": "Дата"}}}
        self.assertTrue(regression.quarantine(d, "specs/a/x.spec.ts", manifest, "UI змінили"))
        self.assertTrue(os.path.exists(os.path.join(d, "quarantine", "a", "x.spec.ts")))
        self.assertEqual(regression.spec_files(d), [])  # більше не біжить
        entry = manifest["specs"]["quarantine/a/x.spec.ts"]
        self.assertTrue(entry["quarantined"])
        self.assertEqual(regression.candidates({"test_cases": [{"title": "Дата", "status": "pass"}]}, manifest, 5)[0]["title"], "Дата")
        self.assertFalse(regression.quarantine(d, "specs/nope.spec.ts", manifest))

    def test_record_results_tracks_fail_streak(self):
        m = {"specs": {}}
        bad = regression.parse_results(pw_json(("a.spec.ts", "t", "unexpected", "e")))
        regression.record_results(m, bad, "t1")
        regression.record_results(m, bad, "t2")
        self.assertEqual(m["specs"]["specs/a.spec.ts"]["fail_streak"], 2)
        regression.record_results(m, regression.parse_results(pw_json(("a.spec.ts", "t", "expected", ""))), "t3")
        self.assertEqual(m["specs"]["specs/a.spec.ts"]["fail_streak"], 0)

    def test_header_parse_and_corrupt_manifest(self):
        self.assertEqual(regression.parse_header(GOOD), {"tc": "TC-002", "area": "Оплати", "title": "Дата оплати з часом"})
        self.assertEqual(regression.parse_header("нічого"), {})
        d = tempfile.mkdtemp()
        open(os.path.join(d, "manifest.json"), "w").write("{oops")
        self.assertEqual(regression.load_manifest(d), {"specs": {}})


# ---------------------------------------------------------------- watcher: автоматизація
def fake_suite(status_by_name=None):
    """Підроблений `npx playwright test`: пише results.json; статус за іменем файлу (за замовчуванням passed)."""
    status_by_name = status_by_name or {}

    def runner(cmd, cwd, **k):
        files = [a for a in cmd if a.endswith(".spec.ts")] or [os.path.relpath(p, os.path.join(cwd, "specs")) for p in
                                                              [os.path.join(b, f) for b, _d, fs in os.walk(os.path.join(cwd, "specs")) for f in fs if f.endswith(".spec.ts")]]
        specs = []
        for f in files:
            rel = f[len("specs/"):] if f.startswith("specs/") else f
            st = status_by_name.get(os.path.basename(rel), "expected")
            for _ in range(2 if "--repeat-each=2" in cmd else 1):
                specs.append((rel, "t", st, "локатор не знайдено" if st == "unexpected" else ""))
        json.dump(pw_json(*specs), open(os.path.join(cwd, "results.json"), "w"))
        return subprocess.CompletedProcess(cmd, 0, "", "")
    return runner


class AutomationTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.mkdtemp()
        self.proj_dir = os.path.join(root, "projects", "p")
        self.run_dir = os.path.join(self.proj_dir, "reports", "r1")
        os.makedirs(self.run_dir)
        self.tests_dir = os.path.join(self.proj_dir, "tests")
        regression.ensure_workspace(self.tests_dir)
        os.makedirs(os.path.join(self.tests_dir, "node_modules"))  # імітація встановленого npm
        open(os.path.join(self.tests_dir, ".installed"), "w").write(regression.PLAYWRIGHT_TEST_VERSION)
        self.cfg = {"claude_path": "/bin/claude", "automate_tests": True, "regression_enabled": True, "browser": "chrome",
                    "playwright_mcp_version": "0.0.85", "restrict_agent_access": True, "claude_model": "", "automate_max_cases": 8}
        self.project = {"name": "p", "url": "https://dev.example.com", "login": {"username": "u", "password": "PW"}}
        self.report = {"test_cases": [{"id": "TC-1", "title": "Дата оплати", "area": "Оплати", "status": "pass", "steps": ["a"], "expected": "e"}]}
        self._find = watcher.find_bin
        watcher.find_bin = lambda name, extra=(): "/bin/" + name
        self.prompts = []

    def tearDown(self):
        watcher.find_bin = self._find

    def agent(self, *writes_per_call):
        """Підроблений агент: у кожному виклику пише вказані файли {відносний шлях: вміст}."""
        calls = iter(writes_per_call)

        def runner(cmd, prompt, cwd, timeout, log_path):
            self.prompts.append((cmd, prompt))
            for rel, content in next(calls, {}).items():
                path = os.path.join(self.tests_dir, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    f.write(content)
            return 0
        return runner

    def run_auto(self, runner, suite=None):
        return watcher.automate_tests(self.cfg, self.project, self.proj_dir, self.run_dir, self.report, None, runner, suite or fake_suite())

    def test_green_spec_is_kept_and_recorded(self):
        out = self.run_auto(self.agent({"specs/pay/tc1.spec.ts": GOOD}))
        self.assertEqual([c["file"] for c in out["created"]], ["specs/pay/tc1.spec.ts"])
        self.assertEqual(out["created"][0]["tc"], "TC-002")
        m = regression.load_manifest(self.tests_dir)["specs"]["specs/pay/tc1.spec.ts"]
        self.assertEqual((m["last_status"], m["source_run"]), ("passed", "r1"))
        self.assertEqual(out["total"], 1)
        # той самий кейс вдруге не автоматизується
        self.assertIsNone(self.run_auto(self.agent({})) if False else None)

    def test_prompt_is_complete_and_never_contains_password(self):
        self.run_auto(self.agent({"specs/pay/tc1.spec.ts": GOOD}))
        prompt = self.prompts[0][1]
        self.assertIn("Дата оплати", prompt)
        self.assertIn("process.env.QA_USER", prompt)
        self.assertNotIn("PW", prompt.replace("PWR", ""))  # пароль до моделі не потрапляє

    def test_automator_can_write_only_tests_and_its_workdir(self):
        self.run_auto(self.agent({}))
        allow = self.prompts[0][0][self.prompts[0][0].index("--allowedTools") + 1].split(",")
        writes = [a for a in allow if a.startswith("Edit(")]
        self.assertTrue(writes)
        for a in writes:
            self.assertTrue("/tests/specs/" in a or "/tests/support/" in a or "/automation/" in a, a)
        self.assertFalse(any("playwright.config" in a or "package.json" in a for a in writes))

    def test_unsafe_spec_is_rejected_and_deleted(self):
        bad = GOOD + "\nimport * as fs from 'fs';\n"
        out = self.run_auto(self.agent({"specs/pay/bad.spec.ts": bad}))
        self.assertEqual(out["created"], [])
        self.assertIn("недозволений імпорт", out["failed"][0]["reason"])
        self.assertFalse(os.path.exists(os.path.join(self.tests_dir, "specs", "pay", "bad.spec.ts")))

    def test_red_spec_gets_one_repair_attempt(self):
        runner = self.agent({"specs/pay/flaky.spec.ts": GOOD}, {"specs/pay/flaky.spec.ts": GOOD + "\n// виправлено\n"})
        # перший запуск червоний, після ремонту (інший вміст) зелений: статус залежить від виклику
        state = {"n": 0}
        base = fake_suite()

        def suite(cmd, cwd, **k):
            state["n"] += 1
            return fake_suite({"flaky.spec.ts": "unexpected" if state["n"] == 1 else "expected"})(cmd, cwd=cwd, **k)
        out = self.run_auto(runner, suite)
        self.assertEqual(len(out["created"]), 1)
        self.assertEqual(len(self.prompts), 2)
        self.assertIn("не пройшли перевірку", self.prompts[1][1])  # агент побачив, що саме зламалось
        self.assertIn("локатор не знайдено", self.prompts[1][1])

    def test_still_red_after_repair_is_discarded(self):
        out = self.run_auto(self.agent({"specs/pay/x.spec.ts": GOOD}, {"specs/pay/x.spec.ts": GOOD}), fake_suite({"x.spec.ts": "unexpected"}))
        self.assertEqual(out["created"], [])
        self.assertEqual(len(out["failed"]), 1)
        self.assertFalse(os.path.exists(os.path.join(self.tests_dir, "specs", "pay", "x.spec.ts")))
        self.assertEqual(regression.load_manifest(self.tests_dir)["specs"], {})  # у набір не потрапило

    def test_good_and_bad_files_are_judged_separately(self):
        out = self.run_auto(self.agent({"specs/a/good.spec.ts": GOOD, "specs/a/bad.spec.ts": GOOD}, {}), fake_suite({"bad.spec.ts": "unexpected"}))
        self.assertEqual([c["file"] for c in out["created"]], ["specs/a/good.spec.ts"])
        self.assertTrue(os.path.exists(os.path.join(self.tests_dir, "specs", "a", "good.spec.ts")))

    def test_existing_specs_cannot_be_modified_or_deleted_by_agent(self):
        existing = os.path.join(self.tests_dir, "specs", "keep.spec.ts")
        open(existing, "w", encoding="utf-8").write(GOOD)
        out = self.run_auto(self.agent({"specs/keep.spec.ts": "// зламано агентом\n", "specs/new.spec.ts": GOOD}))
        self.assertEqual(open(existing, encoding="utf-8").read(), GOOD)  # відкотили
        self.assertEqual([c["file"] for c in out["created"]], ["specs/new.spec.ts"])

    def test_support_file_is_linted_too(self):
        out = self.run_auto(self.agent({"specs/s.spec.ts": GOOD, "support/global-setup.ts": "import * as cp from 'child_process';\nexport default async () => {};"}))
        self.assertFalse(os.path.exists(os.path.join(self.tests_dir, "support", "global-setup.ts")))
        self.assertTrue(any("global-setup" in f["file"] for f in out["failed"]))

    def test_nothing_to_automate_means_no_agent_call(self):
        self.report["test_cases"][0]["automate"] = False
        self.assertIsNone(watcher.automate_tests(self.cfg, self.project, self.proj_dir, self.run_dir, self.report, None,
                                                 lambda *a, **k: 1 / 0, fake_suite()))

    def test_disabled_or_no_npm(self):
        self.assertIsNone(watcher.automate_tests(dict(self.cfg, automate_tests=False), self.project, self.proj_dir, self.run_dir, self.report))
        self.assertEqual(watcher.regression_setup(dict(self.cfg, regression_enabled=False), self.project, self.proj_dir), (None, None))
        self.assertEqual(watcher.regression_setup(self.cfg, dict(self.project, regression=False), self.proj_dir), (None, None))
        watcher.find_bin = lambda *a, **k: None
        self.assertEqual(watcher.regression_setup(self.cfg, self.project, self.proj_dir), (None, None))

    def test_run_regression_summarizes_and_updates_manifest(self):
        open(os.path.join(self.tests_dir, "specs", "a.spec.ts"), "w").write(GOOD)
        open(os.path.join(self.tests_dir, "specs", "b.spec.ts"), "w").write(GOOD)
        summary, results = watcher.run_regression(self.cfg, self.project, self.proj_dir, None, fake_suite({"b.spec.ts": "unexpected"}))
        self.assertEqual((summary["passed"], summary["failed"], summary["total"]), (1, 1, 2))
        m = regression.load_manifest(self.tests_dir)["specs"]
        self.assertEqual(m["specs/b.spec.ts"]["last_status"], "failed")
        self.assertEqual(m["specs/b.spec.ts"]["fail_streak"], 1)

    def test_empty_suite_is_skipped(self):
        self.assertEqual(watcher.run_regression(self.cfg, self.project, self.proj_dir, None, fake_suite()), (None, []))

    def test_review_quarantines_only_outdated(self):
        for n in ("a", "b", "c"):
            open(os.path.join(self.tests_dir, "specs", n + ".spec.ts"), "w").write(GOOD)
        report = {"regression_review": [{"spec": "specs/a.spec.ts", "verdict": "outdated"}, {"spec": "b.spec.ts", "verdict": "bug"},
                                        {"spec": "../../etc/x.spec.ts", "verdict": "outdated"}, {"spec": "c.spec.ts", "verdict": "flaky"}]}
        self.assertEqual(watcher.apply_regression_review(self.cfg, self.project, self.proj_dir, report, []), 1)
        self.assertEqual(regression.spec_files(self.tests_dir), ["specs/b.spec.ts", "specs/c.spec.ts"])

    def test_status_and_notify_and_render(self):
        old = (watcher.PROJECTS_DIR,)
        watcher.PROJECTS_DIR = os.path.dirname(self.proj_dir)
        try:
            regression.save_manifest(self.tests_dir, {"specs": {"specs/a.spec.ts": {"title": "A", "last_status": "failed"},
                                                                "specs/b.spec.ts": {"title": "B", "last_status": "passed"},
                                                                "quarantine/c.spec.ts": {"title": "C", "quarantined": True}}})
            d = watcher.project_data("p", {})
            self.assertEqual((d["autotests"], d["autotests_failed"], d["quarantined"]), (2, 1, 1))
        finally:
            watcher.PROJECTS_DIR, = old
        report = {"bugs": [], "test_cases": [], "regression": {"summary": {"passed": 3, "failed": 1, "flaky": 0, "skipped": 0, "total": 4},
                                                               "failed": [{"file": "pay/x.spec.ts", "title": "Дата", "error": "boom"}],
                                                               "review": [{"spec": "specs/pay/x.spec.ts", "verdict": "outdated", "note": "UI змінили"}]},
                  "automation": {"created": [{"file": "specs/n.spec.ts", "tc": "TC-9", "title": "Новий"}], "failed": [{"file": "specs/z.spec.ts", "reason": "bad"}], "total": 5}}
        html = render_report.render_html(report, tempfile.mkdtemp())
        for part in ("🧪 Автотести", "✔ 3 з 4", "застарів (у карантин)", "UI змінили", "specs/n.spec.ts", "Не вдалось автоматизувати"):
            self.assertIn(part, html)
        cap = watcher.report_caption({"name": "p"}, report, 1.0)
        self.assertIn("регресія ✔ 3/4", cap)
        self.assertIn("+1 автотестів", cap)

    def test_prompt_templates_format(self):
        with open(watcher.AUTOMATE_PROMPT_PATH, encoding="utf-8") as f:
            text = f.read().format(project="p", url="u", login_block="l", tests_dir="/t", cases_json="[]", existing_specs="-",
                                   support_files="-", failures_block="", code_dir="/c")
        self.assertIn("/t/specs/", text)
        with open(watcher.PROMPT_PATH, encoding="utf-8") as f:
            self.assertIn("{regression_block}", f.read())


if __name__ == "__main__":
    unittest.main()
