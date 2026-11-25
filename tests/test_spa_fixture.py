"""SPA Explorer на ЛОКАЛЬНИХ фікстурах (127.0.0.1) у справжньому браузері: history-роутинг, hash-роутинг, Ext JS-подібна адмінка.
Перевіряє наскрізно Explorer → Planner → Assertion Engine та те, що небезпечні кліки й довільні POST не доходять до сервера."""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
sys.path.insert(0, os.path.dirname(__file__))
import asserter  # noqa: E402
import explorer  # noqa: E402
import fixture_ws  # noqa: E402
import planner  # noqa: E402
import spa_fixtures as fx  # noqa: E402

NODE = shutil.which("node")
HAS_CHROME = os.path.exists("/Applications/Google Chrome.app")
CFG = {"browser": "chrome" if HAS_CHROME else "chromium", "explorer_max_pages": 10, "asserter_case_timeout_sec": 40, "asserter_nav_timeout_sec": 10,
       "asserter_budget_min": 4, "asserter_retries": 0}
EXT_SPA = {"enabled": True, "nav_selectors": [".custom-button-maintab"]}


def never(hits, *needles):
    return [h for h in hits if any(n in h for n in needles)]


@unittest.skipUnless(NODE and fixture_ws.node_modules(), "потрібні node і встановлений @playwright/test у projects/*/tests")
class SpaFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.ws = fixture_ws.make_workspace(cls.d)
        cls.servers = {}
        for name, shell, mode in (("hist", fx.HISTORY, "history"), ("hash", fx.HASH, "root"), ("ext", fx.EXT, "root")):
            cls.servers[name] = fx.serve(shell, mode)
        cls.maps, cls.projects, cls.hits = {}, {}, {}

        def run(key, server, spa, name=None):
            proj_dir = os.path.join(cls.d, key)
            os.makedirs(proj_dir)
            project = {"name": name or key, "url": cls.servers[server][1], "smoke_pages": [], "spa": spa}
            fx.HITS.clear()
            m, _delta, err = explorer.explore(project, CFG, cls.ws, proj_dir, node=NODE, base_env=dict(os.environ))
            cls.maps[key], cls.projects[key], cls.hits[key] = m, dict(project, proj_dir=proj_dir, err=err), list(fx.HITS)
        run("hist", "hist", {"enabled": True})
        run("hash", "hash", {"enabled": True})
        run("ext", "ext", EXT_SPA)
        run("ext_off", "ext", {"enabled": False, "nav_selectors": [".custom-button-maintab"]})
        run("ext_post", "ext", dict(EXT_SPA, allow_texts=["Система Оплат"], post_allowlist=[
            {"path": "/api/reports/query", "body_keys": ["q"], "note": "звіти: лише читання"}, {"path": "/api/billing_del_payment", "body_keys": []}]))

    @classmethod
    def tearDownClass(cls):
        for srv, _ in cls.servers.values():
            srv.shutdown()
        shutil.rmtree(cls.d, True)

    def states(self, key):
        return [p for p in self.maps[key]["pages"] if p.get("state_id") and p["state_kind"] != "initial"]

    def by_text(self, key, *texts):
        return next(p for p in self.states(key) if [n["text"] for n in p["nav_path"]] == list(texts))

    # ---- режим вимкнений за замовчуванням
    def test_spa_mode_off_gives_single_page_and_no_clicks(self):
        m = self.maps["ext_off"]
        self.assertIsNotNone(m, self.projects["ext_off"]["err"])
        self.assertEqual(self.states("ext_off"), [])
        self.assertFalse(m["spa_enabled"])
        self.assertEqual(never(self.hits["ext_off"], "/api/tbls/", "/api/reports"), [])

    # ---- history-роутинг
    def test_history_spa_modules_and_tabs_are_separate_states(self):  # різні стани одного URL не зливаються
        orders, customers = self.by_text("hist", "Замовлення"), self.by_text("hist", "Клієнти")
        history = self.by_text("hist", "Клієнти", "Історія")
        self.assertEqual((orders["route"], customers["route"], history["route"]), ("/orders", "/customers", "/customers"))
        self.assertNotEqual(customers["state_id"], history["state_id"])
        self.assertNotEqual(customers["path"], history["path"])
        self.assertEqual(customers["tables"][0]["columns"], ["Ім’я", "Місто"])
        self.assertEqual(history["tables"][0]["columns"], ["Дата", "Подія"])  # інший вміст за тим самим URL
        self.assertEqual(history["state_kind"], "tab")

    def test_history_spa_waits_for_async_content(self):
        orders = self.by_text("hist", "Замовлення")
        self.assertEqual(orders["tables"][0]["columns"], ["№", "Сума"])
        self.assertEqual(orders["tables"][0]["rows"], 3)  # дочекались fetch, а не знімок із «Завантаження…»
        self.assertEqual(orders["load_state"], "ready")
        self.assertTrue(any(r["endpoint"] == "GET /api/orders" for r in orders["requests"]))

    def test_history_spa_dangerous_nav_never_clicked(self):
        skipped = {x["text"]: x["reason"] for x in self.maps["hist"]["pages"][0]["spa"]["skipped_nav"]}
        self.assertEqual(skipped.get("Вийти"), "mutating_text")
        self.assertEqual(skipped.get("Створити замовлення"), "mutating_text")
        self.assertEqual(never(self.hits["hist"], "/create", "/logout"), [])

    # ---- hash-роутинг
    def test_hash_spa_routes_are_kept(self):
        orders = self.by_text("hash", "Замовлення")
        self.assertEqual(orders["route"], "/#/orders")
        self.assertEqual(orders["tables"][0]["rows"], 3)
        self.assertEqual(self.by_text("hash", "Клієнти")["route"], "/#/customers")
        skipped = {x["text"] for x in self.maps["hash"]["pages"][0]["spa"]["skipped_nav"]}
        self.assertIn("Видалити все", skipped)
        self.assertEqual(never(self.hits["hash"], "delete"), [])

    # ---- Ext JS-подібна адмінка
    def test_ext_waits_until_hidden_workspace_becomes_ready(self):  # випадок unoc: панель hidden, доки не прийдуть права
        self.assertIsNone(self.projects["ext"]["err"])
        spa = self.maps["ext"]["pages"][0]["spa"]
        self.assertEqual(spa["ready"], "ready")
        self.assertGreaterEqual(len(self.states("ext")), 5)

    def test_ext_modules_tabs_modal_and_menu(self):
        users = self.by_text("ext", "Користувачі")
        self.assertEqual(users["tables"][0]["columns"], ["Логін", "Статус"])
        self.assertEqual(users["state_kind"], "module")
        admin_tab = self.by_text("ext", "Користувачі", "Адмін. інформація")
        self.assertEqual(admin_tab["state_kind"], "tab")
        self.assertEqual(admin_tab["tables"][0]["columns"], ["Поле", "Значення"])
        self.assertEqual(self.by_text("ext", "Обладнання")["tables"][0]["columns"], ["Модель", "Порт"])
        about = self.by_text("ext", "Про систему")
        self.assertEqual(about["state_kind"], "modal")
        self.assertEqual(about["modal"]["title"], "Про систему")
        spa = self.maps["ext"]["pages"][0]["spa"]
        self.assertEqual(spa["menus"][0]["items"], ["Налаштування", "Експорт даних"])  # меню розпізнано, але пункти не натискались
        self.assertIn("Адміністрування", [h["text"] for h in spa["hidden_nav"]])

    def test_ext_state_reach_path_and_unique_state_ids(self):
        ids = [p["state_id"] for p in self.states("ext")]
        self.assertEqual(len(ids), len(set(ids)))
        tab = self.by_text("ext", "Користувачі", "Адмін. інформація")
        self.assertEqual([r["via"] for r in tab["reach_path"]], ["", "Користувачі", "Адмін. інформація"])

    def test_ext_dangerous_actions_and_unknown_post_never_reach_server(self):
        hits = self.hits["ext"]
        self.assertEqual(never(hits, "billing_del", "/api/auth/logout", "/api/reports/query"), [], hits)
        self.assertEqual([h for h in hits if h.startswith(("PUT", "DELETE", "PATCH"))], [])
        skipped = {x["text"]: x["reason"] for x in self.maps["ext"]["pages"][0]["spa"]["skipped_nav"]}
        self.assertEqual(skipped["Вийти"], "mutating_text")
        self.assertEqual(skipped["Система Оплат"], "mutating_text")  # журнал оплат, але без allow_texts не натискається
        self.assertNotIn("Система Оплат", [n["text"] for p in self.states("ext") for n in p["nav_path"]])

    def test_ext_blocked_post_is_reported_with_hint_not_allowed(self):
        post = {a["endpoint"]: a for a in self.maps["ext"]["post_analysis"]}
        self.assertIn("POST /api/reports/query", post)
        self.assertEqual(post["POST /api/reports/query"]["hint"], "read-like?")
        self.assertIn("no_allowlist", post["POST /api/reports/query"]["reasons"])
        reports = self.by_text("ext", "Звіти")
        self.assertTrue(reports["blocked_requests"])  # стан є, але вміст не завантажився: це видно в карті
        self.assertEqual(reports["tables"], [])

    # ---- allowlist
    def test_allowlisted_post_runs_exactly_as_described_and_unsafe_rule_does_not(self):
        hits = self.hits["ext_post"]
        posts = [h for h in hits if h.startswith("POST")]
        self.assertEqual(posts, ['POST /api/reports/query {"q":"all"}'])
        self.assertEqual(never(hits, "billing_del"), [])
        reports = self.by_text("ext_post", "Звіти")
        self.assertEqual(reports["tables"][0]["columns"], ["Звіт", "Період"])
        self.assertEqual(reports["allowed_posts"], ["POST /api/reports/query"])
        self.assertEqual([a["endpoint"] for a in self.maps["ext_post"]["allowed_posts"]], ["POST /api/reports/query"])

    def test_allow_texts_opens_safe_named_module_but_logout_stays_blocked(self):
        self.assertEqual(self.by_text("ext_post", "Система Оплат")["tables"][0]["columns"], ["Дата", "Сума"])
        self.assertEqual(never(self.hits["ext_post"], "/api/auth/logout"), [])
        skipped = {x["text"] for x in self.maps["ext_post"]["pages"][0]["spa"]["skipped_nav"]}
        self.assertIn("Вийти", skipped)

    # ---- Planner
    def plan(self, key, project=None):
        project = dict(self.projects[key], **(project or {}))
        plan, err = planner.plan_project(self.projects[key]["proj_dir"], project, CFG, "2026-11-25T12:00:00")
        self.assertIsNone(err)
        return plan

    def test_planner_gets_many_more_cases_for_spa_states(self):
        baseline = self.plan("ext_off")
        plan = self.plan("ext")
        self.assertEqual(planner.validate(plan), [])
        self.assertGreater(plan["counts"]["total"], baseline["counts"]["total"] + 6, (baseline["counts"], plan["counts"]))
        state_cases = [c for c in plan["cases"] if c.get("state")]
        self.assertGreaterEqual(len({c["state"]["id"] for c in state_cases}), 5)
        cats = {c["category"] for c in state_cases}
        self.assertTrue({"smoke", "tables"} <= cats, cats)
        self.assertTrue(any("Блок" in "x" or "не-GET" in l for l in plan["limitations"]))
        self.assertTrue(any("Приховане меню SPA" in l for l in plan["limitations"]))

    def test_planner_ids_stable_across_runs_on_spa_map(self):
        a, b = self.plan("ext"), self.plan("ext")
        self.assertEqual([c["id"] for c in a["cases"]], [c["id"] for c in b["cases"]])

    # ---- Assertion Engine: відтворення станів
    def test_asserter_replays_states_and_stays_safe(self):
        plan = self.plan("ext")
        proj = self.projects["ext"]
        fx.HITS.clear()
        doc, err = asserter.run(proj["proj_dir"], proj, CFG, self.ws, node=NODE, now=dt.datetime(2026, 11, 25, 15, 0, 0))
        self.assertIsNone(err)
        executed = {r["plan_id"]: r for r in doc["results"] if r["status"] in ("passed", "failed", "blocked", "error")}
        state_ids = {c["id"] for c in plan["cases"] if c.get("state")}
        ran_states = [r for pid, r in executed.items() if pid in state_ids]
        self.assertGreaterEqual(len(ran_states), 3, doc["counts"])
        bad = [(r["plan_id"], r["status"], r["failure_reason"]) for r in ran_states if r["status"] != "passed"]
        self.assertEqual(bad, [])
        self.assertTrue(any(any("Перехід: «Адмін. інформація»" in s for s in r["steps_completed"]) for r in ran_states))  # вкладка відтворена кліком
        self.assertEqual(never(fx.HITS, "billing_del", "/api/auth/logout", "/api/reports/query"), [], fx.HITS)
        self.assertEqual([h for h in fx.HITS if h.startswith(("POST", "PUT", "DELETE", "PATCH"))], [])
        skipped_ids = {r["plan_id"] for r in doc["results"] if r["status"] == "skipped"}
        for c in plan["cases"]:
            if c["destructive"] or c["execution_mode"] != "auto" or c["needs_human_review"]:
                self.assertIn(c["id"], skipped_ids)

    def test_asserter_refuses_dangerous_or_missing_replay_steps(self):
        plan = self.plan("ext")
        proj = self.projects["ext"]
        base = next(c for c in plan["cases"] if c.get("state") and c["execution_mode"] == "auto" and not c["needs_human_review"])
        step = base["state"]["nav_path"][0]
        danger = json.loads(json.dumps(base))
        danger["state"]["nav_path"] = [dict(step, text="Вийти")]
        missing = json.loads(json.dumps(base))
        missing["state"]["nav_path"] = [dict(step, text="Неіснуючий розділ")]
        for i, c in enumerate((danger, missing)):
            c["id"] = planner.case_id("smoke", "replay-%d" % i)
        bad_plan = dict(plan, cases=[danger, missing])
        with open(os.path.join(proj["proj_dir"], "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(bad_plan, f, ensure_ascii=False)
        fx.HITS.clear()
        doc, err = asserter.run(proj["proj_dir"], proj, CFG, self.ws, node=NODE, now=dt.datetime(2026, 11, 25, 16, 0, 0))
        self.assertIsNone(err)
        by = {r["plan_id"]: r for r in doc["results"]}
        d, m = by[danger["id"]], by[missing["id"]]
        self.assertEqual((d["status"], d["failure_class"]), ("blocked", "policy"))
        self.assertEqual((m["status"], m.get("confidence")), ("failed", "low"))
        self.assertEqual(never(fx.HITS, "/api/auth/logout"), [])
        with open(os.path.join(proj["proj_dir"], "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False)

    def test_history_and_hash_states_replay_in_engine(self):
        for key in ("hist", "hash"):
            self.plan(key)
            proj = self.projects[key]
            doc, err = asserter.run(proj["proj_dir"], proj, CFG, self.ws, node=NODE, now=dt.datetime(2026, 11, 25, 17, 0, 0))
            self.assertIsNone(err, key)
            ran = [r for r in doc["results"] if r["status"] == "passed" and any("Перехід" in s for s in r["steps_completed"])]
            self.assertGreaterEqual(len(ran), 2, (key, doc["counts"], [(r["title"], r["status"], r["failure_reason"]) for r in doc["results"] if r["status"] not in ("passed", "skipped")]))


if __name__ == "__main__":
    unittest.main()
