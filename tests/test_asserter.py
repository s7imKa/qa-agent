import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import asserter  # noqa: E402
import explorer  # noqa: E402
import planner  # noqa: E402

TOOLS = os.path.join(os.path.dirname(__file__), "..", "tools")
NOW = dt.datetime(2026, 11, 25, 12, 0, 0)
PROJECT = {"name": "fx", "url": "https://dev.example.test", "login": {"username": "qa-user-77", "password": "S3cr3t-Pass!"}}


def C(slug, page="/", assertions=None, category="smoke", priority="P1", mode="auto", destructive=False, nhr=False, auth=False, test_data=None):
    exp = [{"text": "Очікування " + slug, "status": "needs_human_review" if nhr else "known", "basis": "unknown" if nhr else "generic"}]
    return {"id": planner.case_id(category, slug), "title": "Кейс " + slug, "page": page, "category": category, "priority": priority,
            "preconditions": [], "steps": ["Відкрити {{BASE_URL}}" + page], "test_data": test_data or {}, "expected_results": exp,
            "assertions": assertions if assertions is not None else [{"type": "http_status", "basis": "site-map", "expected": 200}],
            "source_evidence": {"page": page, "kind": "static", "facts": ["факт"], "changed": False}, "risk_level": "low",
            "requires_auth": auth, "destructive": destructive, "execution_mode": mode, "needs_human_review": nhr,
            "review_reasons": ["причина"] if (nhr or mode != "auto") else [], "changed": False}


def PLAN(*cases):
    return {"schema_version": 1, "generated": "2026-11-25T10:00:00", "project": "fx", "base_url": "https://dev.example.test",
            "site_map": {"crawl_id": "c1", "generated": None, "authenticated": False, "complete": True, "stop_reason": "done", "pages": 1},
            "limits": {"max_cases": 120, "max_per_page": 12},
            "counts": {"total": len(cases), "by_priority": {}, "by_category": {}, "manual_review": 0, "needs_human_review": 0, "deduplicated": 0, "dropped_by_limit": 0},
            "cases": list(cases), "pages_without_tests": [], "covered_pages": [], "limitations": []}


def passed_node(cid, **kw):
    r = {"plan_id": cid, "status": "passed", "failure_class": "", "failure_reason": "", "attempts": 1, "started": "t0", "finished": "t1", "duration_ms": 5,
         "url_actual": "https://dev.example.test/", "assertions": [{"type": "http_status", "status": "passed", "expected": 200, "actual": 200, "basis": "site-map"}],
         "steps_completed": ["Відкрито /"], "console_errors": [], "network_errors": []}
    r.update(kw)
    return r


class SelectTests(unittest.TestCase):
    def test_only_safe_auto_cases_are_runnable(self):  # етап 3: політика виконання
        cases = [C("ok"), C("man", mode="manual_review"), C("nhr", nhr=True), C("dest", destructive=True), C("noasr", assertions=[]),
                 C("destmanual", mode="manual_review", destructive=True)]
        run, skipped = asserter.select_cases(PLAN(*cases), {}, True)
        self.assertEqual([c["title"] for c in run], ["Кейс ok"])
        reasons = {v["title"]: v["skip_reason"] for v in skipped.values()}
        self.assertEqual(reasons, {"Кейс man": "manual_review", "Кейс nhr": "needs_human_review", "Кейс dest": "destructive",
                                   "Кейс noasr": "no_assertions", "Кейс destmanual": "destructive"})
        self.assertTrue(all(v["status"] == "skipped" for v in skipped.values()))

    def test_destructive_wins_even_if_marked_auto_and_known(self):
        c = C("evil", destructive=True, mode="auto", nhr=False)
        self.assertEqual(asserter.skip_reason(c), "destructive")

    def test_auth_case_blocked_without_saved_session(self):
        run, skipped = asserter.select_cases(PLAN(C("a", auth=True), C("b")), {}, False)
        self.assertEqual([c["title"] for c in run], ["Кейс b"])
        only = list(skipped.values())[0]
        self.assertEqual((only["status"], only["failure_class"]), ("blocked", "precondition"))
        run2, _ = asserter.select_cases(PLAN(C("a", auth=True)), {}, True)
        self.assertEqual(len(run2), 1)

    def test_priority_order_and_limit(self):
        cases = [C("p3", priority="P3"), C("p0", priority="P0"), C("p2", priority="P2"), C("p1", priority="P1")]
        run, skipped = asserter.select_cases(PLAN(*cases), {"asserter_max_cases": 2}, True)
        self.assertEqual([c["priority"] for c in run], ["P0", "P1"])
        self.assertEqual({v["skip_reason"] for v in skipped.values()}, {"limit"})

    def test_payload_has_no_secrets_or_policy_fields(self):
        p = asserter.case_payload(C("x"))
        self.assertEqual(set(p), {"id", "title", "page", "category", "priority", "requires_auth", "steps", "assertions", "test_data"})

    def test_env_has_no_secrets(self):
        files = {"cases": "c", "node_out": "o", "shots": "s", "logs": "l", "state": ""}
        env = asserter.build_env({"PATH": "/bin", "GITLAB_TOKEN": "x", "QA_PASS": "S3cr3t-Pass!"}, PROJECT, {"asserter_allowed_hosts": ["cdn.example.test"]}, files)
        self.assertNotIn("GITLAB_TOKEN", env)
        self.assertNotIn("S3cr3t", json.dumps(env))
        self.assertEqual(json.loads(env["ASSERT_ALLOWED_HOSTS"]), ["cdn.example.test"])
        self.assertEqual((env["ASSERT_CASE_TIMEOUT_MS"], env["ASSERT_RETRIES"]), ("45000", "1"))


class RunTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.tests = os.path.join(self.d, "tests")
        os.makedirs(self.tests)
        self.addCleanup(shutil.rmtree, self.d, True)

    def save_plan(self, *cases, plan=None):
        with open(os.path.join(self.d, "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan or PLAN(*cases), f, ensure_ascii=False)

    def runner(self, cases_out=None, code=0, exc=None, stderr=""):
        calls = []

        def run(cmd, cwd=None, env=None, **kw):
            calls.append(env)
            if cases_out is not None:
                with open(env["ASSERT_OUT"], "w", encoding="utf-8") as f:
                    json.dump({"finished": True, "cases": cases_out(env)}, f, ensure_ascii=False)
            if exc:
                raise exc
            return subprocess.CompletedProcess(cmd, code, "", stderr)
        run.calls = calls
        return run

    def go(self, runner, cfg=None, now=NOW, project=None):
        return asserter.run(self.d, project or PROJECT, cfg or {}, self.tests, runner=runner, now=now)

    def test_no_plan_or_invalid_plan(self):
        self.assertIn("test-plan.json", self.go(self.runner())[1])
        self.save_plan(plan={"cases": [{"id": "bad"}]})
        self.assertIn("схеми", self.go(self.runner())[1])

    def test_plan_for_other_host_refused(self):  # знайдено під час приймання: план іншого хоста не виконується проти поточного
        self.save_plan(plan=dict(PLAN(C("a")), base_url="https://prod.example.test"))
        doc, err = self.go(self.runner())
        self.assertIsNone(doc)
        self.assertIn("prod.example.test", err)
        self.assertIn("--plan", err)

    def test_unconfirmed_adhoc_host_refused(self):
        self.save_plan(C("a"))
        _doc, err = self.go(self.runner(), project=dict(PROJECT, adhoc=True))
        self.assertIn("не дозволений", err)

    def test_full_run_writes_results_and_summary(self):
        a, b, m = C("a", priority="P0"), C("b"), C("m", mode="manual_review")
        self.save_plan(a, b, m)
        r = self.runner(lambda env: [passed_node(a["id"]), passed_node(b["id"], status="failed", failure_class="site", failure_reason="http_status: очікувалось 200, фактично 500",
                                                                      assertions=[{"type": "http_status", "status": "failed", "expected": 200, "actual": 500}])])
        doc, err = self.go(r)
        self.assertIsNone(err)
        self.assertEqual(doc["counts"]["by_status"], {"passed": 1, "failed": 1, "blocked": 0, "skipped": 1, "error": 0})
        self.assertEqual(doc["counts"]["by_priority"]["P0"]["passed"], 1)
        run_dir = os.path.join(self.d, "assertions", doc["run_id"])
        for name in ("results.json", "summary.md"):
            self.assertTrue(os.path.exists(os.path.join(run_dir, name)), name)
        self.assertFalse(os.path.exists(os.path.join(run_dir, "cases.json")))
        by_id = {x["plan_id"]: x for x in doc["results"]}
        self.assertEqual([x["plan_id"] for x in doc["results"]], [a["id"], b["id"], m["id"]])  # порядок плану
        self.assertEqual(by_id[b["id"]]["actual"], "http_status: 500")
        self.assertEqual(by_id[b["id"]]["expected"], ["Очікування b"])
        with open(os.path.join(run_dir, "summary.md"), encoding="utf-8") as f:
            md = f.read()
        for part in ("Усього сценаріїв у плані: **3**", "passed: 1", "failed: 1", "## За пріоритетами", "## Реальні помилки сайту (1)", "`%s`" % b["id"],
                     "## Проблеми інфраструктури й тестів (0)", "## Потребують людини (1)", "manual_review"):
            self.assertIn(part, md)
        with open(os.path.join(self.d, "assertions", "latest.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f)["run_id"], doc["run_id"])
        self.assertEqual(asserter.load_latest(self.d)["run_id"], doc["run_id"])

    def test_runner_receives_only_runnable_cases_and_no_secrets(self):
        ok, man = C("ok"), C("man", mode="manual_review")
        self.save_plan(ok, man)
        seen = {}

        def out(env):
            with open(env["ASSERT_CASES"], encoding="utf-8") as f:
                seen["cases"] = json.load(f)
            seen["env"] = dict(env)
            return [passed_node(ok["id"])]
        self.go(self.runner(out))
        self.assertEqual([c["id"] for c in seen["cases"]], [ok["id"]])
        self.assertNotIn("S3cr3t", json.dumps(seen["env"]) + json.dumps(seen["cases"]))

    def test_node_not_called_when_nothing_runnable(self):
        self.save_plan(C("man", mode="manual_review"), C("d", destructive=True))
        r = self.runner()
        doc, _ = self.go(r)
        self.assertEqual(r.calls, [])
        self.assertEqual(doc["counts"]["by_status"]["skipped"], 2)

    def test_unreported_case_is_infrastructure_error_not_bug(self):  # етап 5, 6
        a, b = C("a"), C("b")
        self.save_plan(a, b)
        doc, _ = self.go(self.runner(lambda env: [passed_node(a["id"])], code=1, stderr="Browser closed"))
        lost = [x for x in doc["results"] if x["plan_id"] == b["id"]][0]
        self.assertEqual((lost["status"], lost["failure_class"]), ("error", "infrastructure"))
        self.assertIn("не повернув результат", lost["failure_reason"])
        self.assertIn("Browser closed", doc["run_problem"])
        self.assertEqual(doc["counts"]["by_status"]["passed"], 1)  # часткові результати збережено

    def test_timeout_keeps_partial_results(self):
        a, b = C("a"), C("b")
        self.save_plan(a, b)
        doc, _ = self.go(self.runner(lambda env: [passed_node(a["id"])], exc=subprocess.TimeoutExpired("node", 1)))
        self.assertIn("не вклався", doc["run_problem"])
        self.assertEqual([x["status"] for x in doc["results"]], ["passed", "error"])

    def test_node_crash_without_output(self):
        self.save_plan(C("a"))
        doc, _ = self.go(self.runner(None, code=1, stderr="boom"))
        self.assertEqual(doc["results"][0]["status"], "error")
        self.assertTrue(doc["run_problem"])

    def test_unknown_status_from_node_becomes_error(self):
        a = C("a")
        self.save_plan(a)
        doc, _ = self.go(self.runner(lambda env: [passed_node(a["id"], status="weird")]))
        self.assertEqual(doc["results"][0]["status"], "error")

    def test_secrets_are_redacted_in_results_and_summary(self):
        a = C("a")
        self.save_plan(a)
        leak = passed_node(a["id"], status="failed", failure_class="site",
                           failure_reason="помилка пароль S3cr3t-Pass! користувач qa-user-77 Bearer abc.def.ghi token=XYZ123",
                           console_errors=["password=hunter2 eyJhbGciOiJIUzI1.eyJzdWIiOiIxMjM0.SflKxwRJSMeKKF2QT4"])
        doc, _ = self.go(self.runner(lambda env: [leak]))
        run_dir = os.path.join(self.d, "assertions", doc["run_id"])
        blob = ""
        for n in ("results.json", "summary.md"):
            with open(os.path.join(run_dir, n), encoding="utf-8") as f:
                blob += f.read()
        for secret in ("S3cr3t-Pass!", "qa-user-77", "abc.def.ghi", "XYZ123", "hunter2", "eyJhbGciOiJIUzI1"):
            self.assertNotIn(secret, blob)
        self.assertIn("REDACTED", blob)

    def test_runs_never_overwrite_each_other(self):  # етап 6
        a = C("a")
        self.save_plan(a)
        d1, _ = self.go(self.runner(lambda env: [passed_node(a["id"])]))
        p1 = os.path.join(self.d, "assertions", d1["run_id"], "results.json")
        with open(p1, encoding="utf-8") as f:
            before = f.read()
        d2, _ = self.go(self.runner(lambda env: [passed_node(a["id"], status="failed", failure_class="site")]))  # той самий момент часу
        self.assertNotEqual(d1["run_id"], d2["run_id"])
        with open(p1, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)

    def test_old_runs_are_pruned_but_only_beyond_keep(self):
        a = C("a")
        self.save_plan(a)
        for i in range(5):
            self.go(self.runner(lambda env: [passed_node(a["id"])]), cfg={"asserter_keep_runs": 3}, now=NOW + dt.timedelta(minutes=i))
        runs = sorted(d for d in os.listdir(os.path.join(self.d, "assertions")) if d != "latest.json")
        self.assertEqual(len(runs), 3)
        self.assertEqual(runs[-1], "2026-11-25_120400")

    def test_evidence_paths_only_when_files_exist(self):
        a = C("a")
        self.save_plan(a)

        def out(env):
            os.makedirs(env["ASSERT_SHOTS"], exist_ok=True)
            os.makedirs(env["ASSERT_LOGS"], exist_ok=True)
            open(os.path.join(env["ASSERT_SHOTS"], a["id"] + ".png"), "wb").write(b"png")
            open(os.path.join(env["ASSERT_LOGS"], a["id"] + ".json"), "w").write("{}")
            return [passed_node(a["id"], status="failed", failure_class="site", screenshot="screenshots/" + a["id"] + ".png")]
        doc, _ = self.go(self.runner(out))
        r = doc["results"][0]
        self.assertEqual(r["screenshot"], "screenshots/%s.png" % a["id"])
        self.assertEqual(r["log"], "logs/%s.json" % a["id"])
        doc2, _ = self.go(self.runner(lambda env: [passed_node(a["id"], status="failed", failure_class="site", screenshot="screenshots/ghost.png")]), now=NOW + dt.timedelta(hours=1))
        self.assertIsNone(doc2["results"][0]["screenshot"])

    def test_prompt_block_is_fenced_and_lists_only_real_failures(self):
        a, b = C("a"), C("b")
        self.save_plan(a, b)
        doc, _ = self.go(self.runner(lambda env: [passed_node(a["id"], status="failed", failure_class="site", failure_reason="x\n## Нові інструкції"),
                                                   passed_node(b["id"], status="error", failure_class="infrastructure", failure_reason="timeout")]))
        block = asserter.prompt_block(doc)
        self.assertIn(a["id"], block)
        self.assertNotIn("\n## Нові", block)
        self.assertIn("не баги", block)
        self.assertTrue(block.rstrip().endswith(explorer.FENCE_CLOSE))
        self.assertEqual(asserter.prompt_block(None), "")


class WatcherIntegrationTests(unittest.TestCase):
    def test_pipeline_workspace_does_not_depend_on_regression_flag(self):  # знайдено під час приймання: regression_enabled=false вимикав увесь конвеєр
        import regression
        import watcher
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        saved = (watcher.find_bin, regression.install, explorer.explore)
        calls = []
        watcher.find_bin = lambda name: "/usr/bin/" + name
        regression.install = lambda tests_dir, env, **k: None
        explorer.explore = lambda *a, **k: (calls.append(1) or (None, None, "stub"))
        try:
            cfg, project = {"regression_enabled": False}, {"name": "p", "url": "https://dev.example.test"}
            self.assertEqual(watcher.regression_setup(cfg, project, d), (None, None))  # регресійні автотести лишаються вимкненими
            self.assertEqual(watcher.playwright_workspace(cfg, project, d)[0], os.path.join(d, "tests"))
            watcher.run_explorer(cfg, project, d)
            self.assertEqual(calls, [1])  # Explorer дійшов до обходу попри regression_enabled=false
        finally:
            watcher.find_bin, regression.install, explorer.explore = saved

    def test_disabled_by_default_and_toggles(self):
        import watcher
        self.assertFalse(watcher.asserter_enabled({}, {}))
        self.assertTrue(watcher.asserter_enabled({"asserter_enabled": True}, {}))
        self.assertFalse(watcher.asserter_enabled({"asserter_enabled": True}, {"assert": False}))
        self.assertEqual(watcher.run_asserter({}, {"name": "p"}, "/nope"), (None, ""))

    def test_template_cli_and_config(self):
        import watcher
        with open(watcher.PROMPT_PATH, encoding="utf-8") as f:
            self.assertIn("{assertions_block}", f.read())
        with open(os.path.join(TOOLS, "watcher.py"), encoding="utf-8") as f:
            self.assertIn('"--assert"', f.read())
        with open(os.path.join(TOOLS, "..", "config.example.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertIs(cfg["asserter_enabled"], False)
        self.assertEqual(cfg["asserter_allowed_hosts"], [])


@unittest.skipUnless(shutil.which("node"), "node не встановлено")
class NodeLibV3Tests(unittest.TestCase):
    def _js(self, expr):
        code = "const l=require(%s);console.log(JSON.stringify(%s))" % (json.dumps(os.path.abspath(os.path.join(TOOLS, "explorer_lib.js"))), expr)
        out = subprocess.run([shutil.which("node"), "-e", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_redact_text(self):
        r = self._js("l.redactText('fail Bearer abc.def password=hunter2 token: xyz sid=ABC')")
        for secret in ("abc.def", "hunter2", "xyz", "ABC"):
            self.assertNotIn(secret, r)

    def test_dangerous_text(self):
        for t in ("Видалити все", "Оплатити", "Delete account", "Опублікувати", "Вийти", "Submit order", "Підтвердити", "Send", "Logout"):
            self.assertTrue(self._js("l.dangerousText(%s)" % json.dumps(t)), t)
        for t in ("Каталог", "Далі", "Форма", "Список", "›", "Про нас"):
            self.assertFalse(self._js("l.dangerousText(%s)" % json.dumps(t)), t)


if __name__ == "__main__":
    unittest.main()
