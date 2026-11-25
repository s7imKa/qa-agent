import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
sys.path.insert(0, os.path.dirname(__file__))
import asserter  # noqa: E402
import evidence  # noqa: E402
import planner  # noqa: E402
import validator  # noqa: E402
from test_asserter import C, PLAN, PROJECT, passed_node  # noqa: E402

NOW = dt.datetime(2026, 11, 25, 12, 0, 0)


def failed_node(cid, types=("http_status",), **kw):
    r = passed_node(cid, status="failed", failure_class="site", failure_reason="http_status: очікувалось 200, фактично 500", screenshot="screenshots/%s.png" % cid,
                    assertions=[{"type": t, "status": "failed", "expected": 200, "actual": 500, "basis": "site-map", "target": "#x"} for t in types],
                    console_errors=["boom token=SECRET123"], network_errors=["500 GET /x"])
    r.update(kw)
    return r


def rep(status, types=("http_status",), attempt=1):
    return {"attempt": attempt, "status": status, "failure_class": "site" if status == "failed" else "", "failed_types": list(types) if status == "failed" else [], "failure_reason": ""}


class ClassifyTests(unittest.TestCase):
    orig = {"assertions": [{"type": "http_status", "status": "failed"}]}

    def test_verdict_matrix(self):
        c = validator.classify
        self.assertEqual(c(self.orig, [rep("failed"), rep("failed")]), "confirmed")
        self.assertEqual(c(self.orig, [rep("passed"), rep("passed")]), "not_reproduced")
        self.assertEqual(c(self.orig, [rep("failed"), rep("passed")]), "flaky")
        self.assertEqual(c(self.orig, [rep("error"), rep("error")]), "inconclusive")
        self.assertEqual(c(self.orig, [rep("failed"), rep("error")]), "inconclusive")  # одна невдала спроба не доводить баг
        self.assertEqual(c(self.orig, [rep("blocked"), rep("passed")]), "inconclusive")
        self.assertEqual(c(self.orig, []), "inconclusive")

    def test_other_failure_is_not_a_confirmation(self):
        self.assertEqual(validator.classify(self.orig, [rep("failed", ("h1_count",)), rep("failed", ("h1_count",))]), "inconclusive")

    def test_fingerprint_stable_and_place_specific(self):
        r = {"assertions": [{"type": "b", "status": "failed"}, {"type": "a", "status": "failed"}], "page": "/x", "category": "smoke"}
        self.assertEqual(validator.fingerprint(r, None), validator.fingerprint(dict(r, assertions=list(reversed(r["assertions"]))), None))
        self.assertNotEqual(validator.fingerprint(r, None), validator.fingerprint(dict(r, page="/y"), None))
        self.assertNotEqual(validator.fingerprint(r, None), validator.fingerprint(r, {"state": {"id": "s1"}}))
        self.assertTrue(validator.bug_id(validator.fingerprint(r, None)).startswith("BUG-A"))


class RunTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.tests = os.path.join(self.d, "tests")
        os.makedirs(self.tests)
        self.addCleanup(shutil.rmtree, self.d, True)
        self.ok, self.bad, self.flaky = C("ok", priority="P0"), C("bad", priority="P0"), C("fl", priority="P1")

    def engine_run(self, now=NOW, bad_types=("http_status",)):
        plan = dict(PLAN(self.ok, self.bad, self.flaky), base_url=PROJECT["url"])
        with open(os.path.join(self.d, "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False)

        def run(cmd, cwd=None, env=None, **kw):
            os.makedirs(env["ASSERT_SHOTS"], exist_ok=True)
            os.makedirs(env["ASSERT_LOGS"], exist_ok=True)
            out = [passed_node(self.ok["id"]), failed_node(self.bad["id"], bad_types), failed_node(self.flaky["id"])]
            for r in out:
                if r["status"] == "failed":
                    open(os.path.join(env["ASSERT_SHOTS"], r["plan_id"] + ".png"), "wb").write(b"png-bytes")
                    json.dump({"plan_id": r["plan_id"], "attempts": [{"evidence": {"url": "https://dev.example.test/x", "title": "T", "viewport": {"width": 1440, "height": 900},
                                                                                   "dom": [{"target": "#x", "html": "<b>x</b>"}], "network_log": [{"method": "GET", "status": 500, "url": "u"}],
                                                                                   "console_log": ["error: boom"]}}]}, open(os.path.join(env["ASSERT_LOGS"], r["plan_id"] + ".json"), "w"))
            with open(env["ASSERT_OUT"], "w", encoding="utf-8") as f:
                json.dump({"finished": True, "cases": out}, f, ensure_ascii=False)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        doc, err = asserter.run(self.d, PROJECT, {}, self.tests, runner=run, now=now)
        self.assertIsNone(err)
        return doc

    def repeat_runner(self, behaviour):
        calls = []

        def run(cmd, cwd=None, env=None, **kw):
            calls.append(dict(env))
            with open(env["ASSERT_CASES"], encoding="utf-8") as f:
                ids = [c["id"] for c in json.load(f)]
            cases = [{"plan_id": i, "status": "repeat", "repeats": behaviour(i, int(env["ASSERT_REPEAT"]))} for i in ids]
            with open(env["ASSERT_OUT"], "w", encoding="utf-8") as f:
                json.dump({"finished": True, "cases": cases}, f)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        run.calls = calls
        return run

    def validate(self, behaviour, run_id=None, now=NOW):
        r = self.repeat_runner(behaviour)
        out, err = validator.validate_run(self.d, PROJECT, {}, self.tests, run_id=run_id, runner=r, now=now)
        return out, err, r

    def test_confirmed_flaky_and_clean_cases(self):
        self.engine_run()
        out, err, runner = self.validate(lambda pid, n: [rep("failed", attempt=i + 1) for i in range(n)] if pid == self.bad["id"] else
                                         [rep("failed", attempt=1), rep("passed", attempt=2)])
        self.assertIsNone(err)
        self.assertEqual(out["candidates"], 2)  # лише failed: passed-кейс не відтворюється
        self.assertEqual(out["counts"], {"confirmed": 1, "flaky": 1, "not_reproduced": 0, "inconclusive": 0})
        env = runner.calls[0]
        self.assertEqual((env["ASSERT_REPEAT"], env["ASSERT_RETRIES"]), ("2", "0"))
        self.assertNotIn("S3cr3t", json.dumps(env))

    def test_false_positive_is_filtered(self):
        self.engine_run()
        out, _e, _r = self.validate(lambda pid, n: [rep("passed", attempt=i + 1) for i in range(n)])
        self.assertEqual(out["counts"]["not_reproduced"], 2)
        run_dir = os.path.join(self.d, "assertions", out["run_id"])
        with open(os.path.join(run_dir, "bugs.json"), encoding="utf-8") as f:
            bugs = json.load(f)
        self.assertEqual(bugs["bugs"], [])  # хибні спрацювання не стають багами
        self.assertEqual(len(bugs["doubtful_bugs"]), 2)
        self.assertEqual(bugs["doubtful_bugs"][0]["verification"]["result"], "not_reproduced")

    def test_infrastructure_errors_neither_confirm_nor_dismiss(self):
        self.engine_run()
        out, _e, _r = self.validate(lambda pid, n: [rep("error", attempt=i + 1) for i in range(n)])
        self.assertEqual(out["counts"]["inconclusive"], 2)
        with open(os.path.join(self.d, "assertions", out["run_id"], "bugs.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"schema_version": 1, "run_id": out["run_id"], "bugs": [], "doubtful_bugs": []})

    def test_bug_record_is_report_compatible_and_redacted(self):
        self.engine_run()
        self.validate(lambda pid, n: [rep("failed", attempt=i + 1) for i in range(n)])
        bugs = validator.load_bugs(self.d)
        b = bugs["bugs"][0]
        for k in ("id", "title", "severity", "area", "url", "steps", "expected", "actual", "evidence", "console", "network", "how_found", "flaky", "plan_id", "result_id", "verification"):
            self.assertIn(k, b)
        self.assertEqual(b["severity"], "major")  # P0
        self.assertTrue(b["result_id"].endswith(":" + b["plan_id"]))
        self.assertEqual(b["verification"]["result"], "reproduced")
        self.assertEqual(b["verification"]["attempts"], 3)
        self.assertNotIn("SECRET123", json.dumps(bugs))
        self.assertTrue(any("очікувалось 200" in s for s in b["steps"]))

    def test_second_run_marks_bug_recurring_and_keeps_history(self):
        d1 = self.engine_run(now=NOW)
        out1, _e, _r = self.validate(lambda pid, n: [rep("failed") for _ in range(n)], run_id=d1["run_id"])
        first = open(os.path.join(self.d, "assertions", d1["run_id"], "validation.json"), encoding="utf-8").read()
        d2 = self.engine_run(now=NOW + dt.timedelta(hours=1))
        out2, _e, _r = self.validate(lambda pid, n: [rep("failed") for _ in range(n)], run_id=d2["run_id"], now=NOW + dt.timedelta(hours=1))
        bug2 = validator.load_bugs(self.d, d2["run_id"])["bugs"][0]
        self.assertEqual((bug2["status"], bug2["first_seen_run"]), ("recurring", d1["run_id"]))
        self.assertEqual(open(os.path.join(self.d, "assertions", d1["run_id"], "validation.json"), encoding="utf-8").read(), first)  # минулий запуск не змінено

    def test_no_failures_means_no_node_call(self):
        plan = dict(PLAN(self.ok), base_url=PROJECT["url"])
        with open(os.path.join(self.d, "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f)
        asserter.run(self.d, PROJECT, {}, self.tests, runner=lambda cmd, cwd=None, env=None, **kw: (json.dump({"finished": True, "cases": [passed_node(self.ok["id"])]}, open(env["ASSERT_OUT"], "w")),
                                                                                                         subprocess.CompletedProcess(cmd, 0, "", ""))[1], now=NOW)
        r = self.repeat_runner(lambda pid, n: [])
        out, err = validator.validate_run(self.d, PROJECT, {}, self.tests, runner=r, now=NOW)
        self.assertEqual((out["candidates"], r.calls), (0, []))

    def test_missing_results_and_bad_run_id(self):
        self.assertIn("немає результатів", validator.validate_run(self.d, PROJECT, {}, self.tests)[1])
        self.assertIn("некоректний", validator.validate_run(self.d, PROJECT, {}, self.tests, run_id="../etc")[1])

    def test_node_crash_gives_inconclusive_not_fake_bug(self):
        self.engine_run()
        r = lambda cmd, cwd=None, env=None, **kw: subprocess.CompletedProcess(cmd, 1, "", "Browser closed")  # noqa: E731
        out, err = validator.validate_run(self.d, PROJECT, {}, self.tests, runner=r, now=NOW)
        self.assertEqual(out["counts"]["inconclusive"], 2)
        self.assertIn("Browser closed", out["run_problem"])

    def test_merge_into_report_copies_evidence_and_skips_llm_reverify(self):
        self.engine_run()
        self.validate(lambda pid, n: [rep("failed") for _ in range(n)] if pid == self.bad["id"] else [rep("passed") for _ in range(n)])
        report = {"bugs": [{"id": "BUG-001", "title": "від агента"}]}
        run_dir = os.path.join(self.d, "reports", "r1")
        os.makedirs(run_dir)
        res = validator.merge_into_report(report, validator.load_bugs(self.d), self.d, run_dir)
        self.assertEqual(res, {"added": 1, "doubtful": 1})
        added = [b for b in report["bugs"] if b.get("source") == "assertion_engine"][0]
        self.assertTrue(os.path.isfile(os.path.join(run_dir, added["evidence"][0])))
        self.assertEqual(len(report["doubtful_bugs"]), 1)
        self.assertEqual(validator.merge_into_report(report, validator.load_bugs(self.d), self.d, run_dir), {"added": 0, "doubtful": 0})  # дублі пропускаються
        self.assertEqual(validator.merge_into_report(report, None, self.d, run_dir), {"added": 0, "doubtful": 0})
        import watcher
        todo = [b for b in report["bugs"] if not b.get("verification")]
        self.assertEqual([b["id"] for b in todo], ["BUG-001"])  # LLM-верифікатор бере лише баги без детермінованої перевірки
        self.assertTrue(watcher.validator is validator)

    def test_prompt_block_fenced_and_honest_about_false_positives(self):
        self.engine_run()
        out, _e, _r = self.validate(lambda pid, n: [rep("passed") for _ in range(n)])
        block = validator.prompt_block(out)
        self.assertIn("НЕ є багами", block)
        self.assertTrue(block.rstrip().endswith("КІНЕЦЬ ДАНИХ САЙТУ>>>"))
        self.assertEqual(validator.prompt_block({"candidates": 0}), "")


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.tests = os.path.join(self.d, "tests")
        os.makedirs(self.tests)
        self.addCleanup(shutil.rmtree, self.d, True)

    def make_run(self):
        t = RunTests("test_confirmed_flaky_and_clean_cases")
        t.d, t.tests = self.d, self.tests
        t.ok, t.bad, t.flaky = C("ok"), C("bad"), C("fl")
        return t, t.engine_run()

    def test_run_writes_index_with_hashes_and_packages(self):
        t, doc = self.make_run()
        run_dir = os.path.join(self.d, "assertions", doc["run_id"])
        with open(os.path.join(run_dir, "evidence.json"), encoding="utf-8") as f:
            idx = json.load(f)
        kinds = {e["kind"] for e in idx["items"]}
        self.assertTrue({"screenshot", "log", "package"} <= kinds)
        e = [x for x in idx["items"] if x["kind"] == "package" and x["plan_id"] == t.bad["id"]][0]
        self.assertEqual(e["result_id"], evidence.result_id(doc["run_id"], t.bad["id"]))
        self.assertEqual(len(e["sha256"]), 64)
        with open(os.path.join(run_dir, e["path"]), encoding="utf-8") as f:
            pack = json.load(f)
        self.assertEqual((pack["url"], pack["viewport"]["width"]), ("https://dev.example.test/x", 1440))
        self.assertEqual(pack["dom"][0]["html"], "<b>x</b>")
        self.assertTrue(pack["network_log"] and pack["console_log"] and pack["repro_steps"])
        self.assertNotIn("SECRET123", json.dumps(pack))
        self.assertEqual(evidence.verify_integrity(run_dir, idx), [])
        self.assertTrue(all(x["plan_id"] == t.bad["id"] for x in evidence.for_result(idx, t.bad["id"])))

    def test_integrity_check_detects_tampering_and_loss(self):
        t, doc = self.make_run()
        run_dir = os.path.join(self.d, "assertions", doc["run_id"])
        with open(os.path.join(run_dir, "evidence.json"), encoding="utf-8") as f:
            idx = json.load(f)
        shot = os.path.join(run_dir, "screenshots", t.bad["id"] + ".png")
        open(shot, "wb").write(b"tampered")
        os.remove(os.path.join(run_dir, "evidence", t.flaky["id"] + ".json"))
        problems = " ".join(evidence.verify_integrity(run_dir, idx))
        self.assertIn("SHA-256", problems)
        self.assertIn("файл зник", problems)

    def test_passed_and_skipped_have_no_package(self):
        t, doc = self.make_run()
        pk = os.listdir(os.path.join(self.d, "assertions", doc["run_id"], "evidence"))
        self.assertEqual(sorted(pk), sorted([t.bad["id"] + ".json", t.flaky["id"] + ".json"]))

    def test_repro_steps_replace_placeholders_and_describe_state(self):
        case = {"steps": ["Відкрити {{BASE_URL}}/x"], "state": {"nav_path": [{"text": "Користувачі"}, {"text": "Вкладка"}]}}
        steps = evidence.repro_steps(case, {"assertions": [{"type": "t", "status": "failed", "expected": 1, "actual": 2}]}, "https://dev.example.test/")
        self.assertEqual(steps[0], "Відкрити https://dev.example.test/x")
        self.assertIn("«Користувачі» → «Вкладка»", steps[1])
        self.assertIn("очікувалось 1, фактично 2", steps[2])


class StaticTests(unittest.TestCase):
    def test_engine_supports_repeat_mode_evidence_and_trace(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "tools", "asserter.js"), encoding="utf-8") as f:
            js = f.read()
        for part in ("ASSERT_REPEAT", "collectEvidence", "ctx.tracing.start", "network_log", "console_log", "repeats:", "ASSERT_TRACE"):
            self.assertIn(part, js)
        self.assertNotIn("RETRIES > 0 && REPEAT", js)

    def test_watcher_cli_and_config(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "tools", "watcher.py"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn('"--validate"', src)
        self.assertIn("validator.validate_run", src)
        with open(os.path.join(os.path.dirname(__file__), "..", "config.example.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual((cfg["validator_enabled"], cfg["validator_reruns"], cfg["asserter_trace"]), (True, 2, False))

    def test_planner_schema_unaffected(self):
        self.assertEqual(planner.validate(dict(PLAN(C("a")), base_url="x")), [])


if __name__ == "__main__":
    unittest.main()
