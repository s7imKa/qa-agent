"""Responsive, Visual, Accessibility, API, State, Cross-browser: чиста логіка (без браузера)."""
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
import crossbrowser  # noqa: E402
import planner  # noqa: E402
from test_asserter import C, PLAN, PROJECT as ASSERT_PROJECT, passed_node  # noqa: E402
from test_planner import P, PROJECT, by_cat, plan_of  # noqa: E402

TOOLS = os.path.join(os.path.dirname(__file__), "..", "tools")
NODE = shutil.which("node")
SAMPLE = {"method": "GET", "endpoint": "/api/orders", "status": 200, "own": True, "content_type": "application/json", "json_keys": ["[].id", "[].sum"]}


def types(case):
    return {a["type"] for a in case["assertions"]}


class PlannerQualityTests(unittest.TestCase):
    def test_responsive_tablet_and_mobile_cases(self):
        plan = plan_of(P("/", depth=0, viewport_meta=True))
        rsp = by_cat(plan, "responsive")
        self.assertEqual(sorted(c["title"].split(",")[0] for c in rsp), ["Адаптивність: mobile", "Адаптивність: tablet"])
        mobile = [c for c in rsp if "mobile" in c["title"]][0]
        self.assertIn("touch_targets", types(mobile))
        vps = {(a["viewport"]["width"], a["viewport"]["height"]) for a in mobile["assertions"]}
        self.assertEqual(vps, {(390, 844)})
        self.assertEqual({(a["viewport"]["width"]) for c in rsp if "tablet" in c["title"] for a in c["assertions"]}, {768})

    def test_no_responsive_cases_without_viewport_meta_or_for_states(self):
        self.assertEqual(by_cat(plan_of(P("/", depth=0, viewport_meta=False)), "responsive"), [])
        st = P("/@x", depth=1, state_id="s1", state_kind="module", route="/", nav_path=[{"text": "X", "css": ".n", "n": 0}])
        self.assertEqual([c for c in by_cat(plan_of(st), "responsive") if c["page"] == "/@x"], [])

    def test_visual_case_is_heuristic_and_generic(self):
        c = by_cat(plan_of(P("/", depth=0)), "visual")[0]
        self.assertEqual(types(c), {"no_broken_images", "no_clipped_text", "no_overlapping_elements"})
        self.assertEqual(c["priority"], "P3")
        self.assertTrue(all(a["basis"] == "generic" for a in c["assertions"]))

    def test_accessibility_uses_axe_for_pages_and_states(self):
        st = P("/@x", depth=1, state_id="s1", state_kind="module", route="/", nav_path=[{"text": "X", "css": ".n", "n": 0}])
        plan = plan_of(P("/", depth=0, state_id="i", state_kind="initial", route="/"), st)
        axe = by_cat(plan, "accessibility")
        self.assertEqual(len(axe), 2)
        a = axe[0]["assertions"][0]
        self.assertEqual((a["type"], a["tags"], a["impact_min"]), ("axe_no_violations", ["wcag2a", "wcag2aa"], "serious"))
        self.assertTrue(any(c.get("state") for c in axe))

    def test_api_cases_from_observed_samples_only(self):
        third = dict(SAMPLE, endpoint="/g/collect", own=False)
        post = dict(SAMPLE, method="POST", endpoint="/api/x")
        bad = dict(SAMPLE, endpoint="/api/err", status=500)
        plan = plan_of(P("/", depth=0, api_samples=[SAMPLE, third, post, bad]))
        api = by_cat(plan, "api")
        self.assertEqual(len(api), 1)
        a = api[0]["assertions"]
        self.assertEqual([x["endpoint"] for x in a], ["/api/orders"])
        self.assertEqual((a[0]["type"], a[0]["method"], a[0]["status"], a[0]["json_keys"]), ("api_observed", "GET", 200, ["[].id", "[].sum"]))
        self.assertEqual(by_cat(plan_of(P("/", depth=0)), "api"), [])

    def test_same_api_set_on_many_pages_gives_one_case(self):
        plan = plan_of(P("/", depth=0, api_samples=[SAMPLE]), P("/a", depth=1, api_samples=[SAMPLE]))
        self.assertEqual(len(by_cat(plan, "api")), 1)

    def test_session_case_only_for_authenticated_map(self):
        anon = plan_of(P("/", depth=0))
        self.assertEqual([c for c in by_cat(anon, "state")], [])
        authed = plan_of(P("/", depth=0), authenticated=True)
        c = by_cat(authed, "state")[0]
        self.assertEqual((c["assertions"][0]["type"], c["priority"], c["requires_auth"]), ("session_survives_reload", "P1", True))

    def test_state_scenarios_come_from_config_and_respect_safety(self):
        project = dict(PROJECT, state_scenarios=[
            {"name": "Кошик зберігається", "page": "/", "safe": True, "steps": [{"action": "click", "text": "У кошик"}, {"action": "reload"}, {"action": "expect_visible", "text": "1"}]},
            {"name": "Небезпечний", "safe": True, "mutates": True, "steps": [{"action": "click", "text": "Купити"}]},
            {"name": "Без safe", "steps": [{"action": "reload"}]},
            {"name": "Погана дія", "steps": [{"action": "fill", "text": "x"}]},
            {"steps": []}])
        plan = planner.build_plan(__import__("test_planner").MAP(P("/", depth=0)), None, project, {}, "2026-11-25T12:00:00")
        sc = {c["title"].split(": ", 1)[1]: c for c in by_cat(plan, "state")}
        self.assertEqual(sc["Кошик зберігається"]["execution_mode"], "auto")
        self.assertFalse(sc["Кошик зберігається"]["destructive"])
        self.assertEqual(sc["Кошик зберігається"]["expected_results"][0]["basis"], "project-config")
        self.assertEqual((sc["Небезпечний"]["execution_mode"], sc["Небезпечний"]["destructive"]), ("manual_review", True))
        self.assertEqual(sc["Без safe"]["execution_mode"], "manual_review")
        self.assertNotIn("Погана дія", sc)
        self.assertTrue(any("Погана дія" in x and "відхилено" in x for x in plan["limitations"]))
        self.assertEqual(planner.validate(plan), [])

    def test_everything_validates_and_ids_are_stable(self):
        pages = [P("/", depth=0, api_samples=[SAMPLE]), P("/a", depth=1)]
        a, b = plan_of(*pages, authenticated=True), plan_of(*reversed(pages), authenticated=True)
        self.assertEqual(planner.validate(a), [])
        self.assertEqual([c["id"] for c in a["cases"]], [c["id"] for c in b["cases"]])
        self.assertTrue(all(c["id"].startswith("TP-") for c in a["cases"]))


class AxeSetupTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_installs_only_when_missing_and_allowed(self):
        calls = []

        def runner(cmd, **kw):
            calls.append(cmd)
            os.makedirs(os.path.join(self.d, "node_modules", "axe-core"), exist_ok=True)
            open(os.path.join(self.d, "node_modules", "axe-core", "axe.min.js"), "w").write("//axe")
            return subprocess.CompletedProcess(cmd, 0, "", "")
        path, err = asserter.ensure_axe(self.d, {}, runner=runner)
        self.assertIsNone(err)
        self.assertTrue(path.endswith("axe.min.js"))
        self.assertIn("--no-save", calls[0])
        self.assertEqual(asserter.ensure_axe(self.d, {}, runner=runner)[0], path)
        self.assertEqual(len(calls), 1)  # другий виклик пакет уже бачить

    def test_disabled_install_and_failure_do_not_crash(self):
        path, err = asserter.ensure_axe(self.d, {"asserter_install_axe": False})
        self.assertEqual(path, "")
        self.assertIn("вимкнено", err)
        bad = lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1, "", "network down")  # noqa: E731
        self.assertIn("network down", asserter.ensure_axe(self.d, {}, runner=bad)[1])

    def test_needs_axe_and_env(self):
        axe = C("a", assertions=[{"type": "axe_no_violations", "basis": "generic"}])
        self.assertTrue(asserter.needs_axe([axe]))
        self.assertFalse(asserter.needs_axe([C("b")]))
        env = asserter.build_env({"PATH": "/bin"}, {"url": "https://x.test"}, {"asserter_trace": True}, {"cases": "c", "node_out": "o", "shots": "s", "logs": "l", "state": "", "axe": "/x/axe.min.js"})
        self.assertEqual((env["ASSERT_AXE_PATH"], env["ASSERT_TRACE"]), ("/x/axe.min.js", "1"))


class CrossBrowserTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.tests = os.path.join(self.d, "tests")
        os.makedirs(self.tests)
        self.addCleanup(shutil.rmtree, self.d, True)
        self.a, self.b, self.c = C("a", priority="P1"), C("b", priority="P0"), C("c", priority="P2")
        plan = dict(PLAN(self.a, self.b, self.c), base_url=ASSERT_PROJECT["url"])
        with open(os.path.join(self.d, "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False)

        def engine(cmd, cwd=None, env=None, **kw):
            os.makedirs(env["ASSERT_SHOTS"], exist_ok=True)
            with open(env["ASSERT_OUT"], "w", encoding="utf-8") as f:
                json.dump({"finished": True, "cases": [passed_node(self.a["id"]), passed_node(self.b["id"]), passed_node(self.c["id"], status="failed", failure_class="site")]}, f)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        self.doc, err = asserter.run(self.d, ASSERT_PROJECT, {}, self.tests, runner=engine)
        self.assertIsNone(err)

    def matrix(self, per_browser, cfg=None):
        calls = []

        def runner(cmd, cwd=None, env=None, **kw):
            b = env["QA_BROWSER"]
            calls.append(b)
            out = per_browser.get(b)
            if out is None:
                json.dump({"finished": True, "fatal": "browser_not_installed:" + b, "cases": []}, open(env["ASSERT_OUT"], "w"))
                return subprocess.CompletedProcess(cmd, 1, "", "не встановлено")
            cases = [{"plan_id": pid, "status": st, "failure_reason": "differs" if st == "failed" else ""} for pid, st in out.items()]
            json.dump({"finished": True, "cases": cases}, open(env["ASSERT_OUT"], "w"))
            return subprocess.CompletedProcess(cmd, 0, "", "")
        out, err = crossbrowser.run_matrix(self.d, ASSERT_PROJECT, dict({"browser": "chrome"}, **(cfg or {})), self.tests, runner=runner)
        return out, err, calls

    def test_verdict_matrix(self):
        v = crossbrowser.verdict
        self.assertEqual((v("passed", "passed"), v("passed", "failed"), v("failed", "passed"), v("failed", "failed")), ("same", "browser_specific", "primary_only", "same"))
        self.assertEqual((v("passed", "error"), v("passed", "blocked"), v("passed", None)), ("inconclusive",) * 3)

    def test_detects_browser_specific_failure_and_missing_browser(self):
        out, err, calls = self.matrix({"firefox": {self.a["id"]: "failed", self.b["id"]: "passed", self.c["id"]: "failed"}})
        self.assertIsNone(err)
        self.assertEqual(calls, ["firefox", "webkit"])
        self.assertEqual(out["counts"]["browser_specific"], 1)
        self.assertEqual(out["counts"]["same"], 2)
        row = [r for r in out["rows"] if r["plan_id"] == self.a["id"]][0]
        self.assertEqual((row["statuses"]["chrome"], row["statuses"]["firefox"], row["verdicts"]["firefox"]), ("passed", "failed", "browser_specific"))
        wk = [b for b in out["browsers"] if b["browser"] == "webkit"][0]
        self.assertEqual((wk["available"], wk["hint"]), (False, "npx playwright install webkit"))
        run_dir = os.path.join(self.d, "assertions", self.doc["run_id"])
        self.assertTrue(os.path.exists(os.path.join(run_dir, "crossbrowser.json")))
        with open(os.path.join(run_dir, "crossbrowser-summary.md"), encoding="utf-8") as f:
            md = f.read()
        self.assertIn("npx playwright install webkit", md)
        self.assertIn(self.a["id"], md)

    def test_picks_by_priority_and_limit_and_skips_primary_browser(self):
        out, _e, calls = self.matrix({"webkit": {}}, {"crossbrowser_max_cases": 2, "crossbrowser_browsers": ["chrome", "webkit"]})
        self.assertEqual(calls, ["webkit"])  # основний браузер у матрицю не входить
        self.assertEqual([r["priority"] for r in out["rows"]], ["P0", "P1"])

    def test_primary_results_are_not_modified(self):
        run_dir = os.path.join(self.d, "assertions", self.doc["run_id"])
        before = open(os.path.join(run_dir, "results.json"), encoding="utf-8").read()
        self.matrix({"firefox": {}, "webkit": {}})
        self.assertEqual(open(os.path.join(run_dir, "results.json"), encoding="utf-8").read(), before)

    def test_errors_without_runs_or_browsers(self):
        self.assertIn("немає результатів", crossbrowser.run_matrix(tempfile.mkdtemp(), ASSERT_PROJECT, {}, self.tests)[1])
        self.assertIn("не задано", self.matrix({}, {"crossbrowser_browsers": ["chrome"]})[1])


@unittest.skipUnless(NODE, "node не встановлено")
class NodeBitsTests(unittest.TestCase):
    def _js(self, expr):
        code = "const l=require(%s);console.log(JSON.stringify(%s))" % (json.dumps(os.path.abspath(os.path.join(TOOLS, "explorer_lib.js"))), expr)
        out = subprocess.run([NODE, "-e", code], capture_output=True, text=True, timeout=20)
        self.assertEqual(out.returncode, 0, out.stderr)
        return json.loads(out.stdout)

    def test_json_keys_names_only(self):
        self.assertEqual(self._js("l.jsonKeys([{id:1,secret:'x'},{id:2}])"), ["[].id", "[].secret"])
        self.assertEqual(self._js("l.jsonKeys({a:1,b:{c:2}})"), ["a", "b"])
        self.assertEqual(self._js("l.jsonKeys('text')"), [])

    def test_viewports_and_dedupe(self):
        self.assertEqual(self._js("l.VIEWPORTS"), {"desktop": {"width": 1440, "height": 900}, "tablet": {"width": 768, "height": 1024}, "mobile": {"width": 390, "height": 844}})
        self.assertEqual(len(self._js("l.dedupeSamples([{method:'GET',endpoint:'/a',status:200},{method:'GET',endpoint:'/a',status:200},{method:'GET',endpoint:'/a',status:500},null])")), 2)

    def test_scenario_validation_matches_python(self):
        good = {"name": "n", "steps": [{"action": "click", "text": "A"}, {"action": "reload"}, {"action": "expect_storage", "local": "cart"}]}
        bad = {"name": "n", "steps": [{"action": "fill", "text": "x"}, {"action": "goto", "path": "http://evil"}, {"action": "click"}]}
        self.assertEqual(self._js("l.scenarioProblems(%s)" % json.dumps(good)), [])
        self.assertEqual(len(self._js("l.scenarioProblems(%s)" % json.dumps(bad))), 3)
        self.assertEqual(planner._scenario_problems(good), [])
        self.assertEqual(len(planner._scenario_problems(bad)), 3)


class StaticTests(unittest.TestCase):
    def test_engine_has_all_new_assertion_types(self):
        with open(os.path.join(TOOLS, "asserter.js"), encoding="utf-8") as f:
            js = f.read()
        for t in ("no_broken_images", "no_clipped_text", "no_overlapping_elements", "touch_targets", "axe_no_violations", "api_observed", "session_survives_reload", "state_scenario"):
            self.assertIn("async %s(a, x)" % t, js)
        self.assertIn("browser_not_installed", js)
        self.assertIn("BROWSER === 'firefox'", js)

    def test_scenarios_cannot_bypass_click_safety(self):
        with open(os.path.join(TOOLS, "asserter.js"), encoding="utf-8") as f:
            js = f.read()
        body = js[js.index("async state_scenario(a, x)"):js.index("async no_horizontal_overflow")]
        self.assertIn("spaMutatingText", body)
        self.assertIn("SPA_ALLOW", body)
        self.assertNotIn(".fill(", body)  # сценарій нічого не вводить

    def test_config_keys(self):
        with open(os.path.join(TOOLS, "..", "config.example.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual((cfg["crossbrowser_enabled"], cfg["crossbrowser_browsers"], cfg["asserter_install_axe"]), (False, ["firefox", "webkit"], True))
        with open(os.path.join(TOOLS, "watcher.py"), encoding="utf-8") as f:
            self.assertIn('"--crossbrowser"', f.read())


if __name__ == "__main__":
    unittest.main()
