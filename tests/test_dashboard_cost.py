"""Cost Control і HTML Dashboard: чиста логіка без браузера."""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import cost  # noqa: E402
import dashboard  # noqa: E402

NOW = dt.datetime(2026, 11, 25, 12, 0, 0)


def entry(ts, project="p", minutes=5, tokens=1000, **kw):
    e = {"ts": ts, "project": project, "kind": "auto", "minutes": minutes, "phases": {"claude": 120, "explorer": 30},
         "tokens": {"input": tokens, "output": 0, "cache_read": 0, "cache_write": 0, "messages": 1, "models": {}}}
    e.update(kw)
    return e


class CostTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def test_phases_accumulate_even_on_error(self):
        t = [0.0]
        ph = cost.Phases(clock=lambda: t[0])

        def work(n):
            t[0] += n
            return n
        self.assertEqual(ph.time("explorer", work, 5), 5)
        ph.time("explorer", work, 2.5)
        with self.assertRaises(RuntimeError):
            ph.time("claude", lambda: (_ for _ in ()).throw(RuntimeError("x")))
        ph.add("verify", 4)
        self.assertEqual(ph.seconds()["explorer"], 7.5)
        self.assertEqual(ph.seconds()["verify"], 4.0)

    def test_tokens_from_transcripts_counts_only_window_dedupes_and_never_reads_text(self):
        home = os.path.join(self.d, "home")
        proj = "/Users/x/Work/qa-agent/projects/shop"
        base = os.path.join(home, ".claude", "projects")
        os.makedirs(os.path.join(base, cost.claude_slug(proj)))
        os.makedirs(os.path.join(base, cost.claude_slug(proj + "/reports/r1/verify/BUG-1")))  # cwd верифікатора: підкаталог
        os.makedirs(os.path.join(base, cost.claude_slug("/Users/x/Work/qa-agent")))  # корінь: чужа сесія, не рахуємо

        def line(ts, mid, inp, out, model="claude-sonnet-5-5", cr=0, cw=0, typ="assistant"):
            return json.dumps({"type": typ, "timestamp": ts, "uuid": mid, "message": {"id": mid, "model": model, "content": "СЕКРЕТНИЙ ТЕКСТ",
                                                                                      "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": cr, "cache_creation_input_tokens": cw}}})
        a = os.path.join(base, cost.claude_slug(proj), "s1.jsonl")
        open(a, "w").write("\n".join([line("2026-11-25T10:00:10Z", "m1", 100, 50, cr=900, cw=10), line("2026-11-25T10:00:10Z", "m1", 100, 50, cr=900, cw=10),  # дубль
                                      line("2026-11-25T10:05:00Z", "m2", 7, 3), line("2026-11-25T09:00:00Z", "old", 999, 999), line("2026-11-25T10:01:00Z", "u1", 1, 1, typ="user")]))
        b = os.path.join(base, cost.claude_slug(proj + "/reports/r1/verify/BUG-1"), "s2.jsonl")
        open(b, "w").write(line("2026-11-25T10:02:00Z", "m3", 20, 5, model="claude-haiku-5-5"))
        open(os.path.join(base, cost.claude_slug("/Users/x/Work/qa-agent"), "s3.jsonl"), "w").write(line("2026-11-25T10:02:00Z", "mx", 5000, 5000))
        since = dt.datetime(2026, 11, 25, 10, 0, 0, tzinfo=dt.timezone.utc).timestamp()
        until = dt.datetime(2026, 11, 25, 10, 10, 0, tzinfo=dt.timezone.utc).timestamp()
        for f in (a, b):
            os.utime(f, (until, until))
        t = cost.tokens_in_window(proj, since, until, home=home)
        self.assertEqual((t["input"], t["output"], t["cache_read"], t["cache_write"], t["messages"]), (127, 58, 900, 10, 3))
        self.assertEqual(set(t["models"]), {"claude-sonnet-5-5", "claude-haiku-5-5"})
        self.assertNotIn("СЕКРЕТНИЙ", json.dumps(t, ensure_ascii=False))
        self.assertEqual(cost.total_tokens(t), 127 + 58 + 10)
        self.assertIsNone(cost.tokens_in_window("/no/such", since, until, home=home))
        self.assertIsNone(cost.tokens_in_window(proj, 0, 1, home=home))

    def test_estimate_usd_only_with_prices(self):
        t = {"models": {"claude-sonnet-5-5": {"input": 1_000_000, "output": 100_000, "cache_read": 0, "cache_write": 0}}}
        self.assertIsNone(cost.estimate_usd(t, {}))
        self.assertIsNone(cost.estimate_usd(t, {"other": {"input": 1}}))
        self.assertEqual(cost.estimate_usd(t, {"claude-sonnet-5-5": {"input": 3, "output": 15}}), 4.5)
        self.assertEqual(cost.estimate_usd(t, {"sonnet": {"input": 3, "output": 15}}), 4.5)  # збіг за частиною назви

    def test_ledger_roundtrip_filters_and_survives_garbage(self):
        path = os.path.join(self.d, "ledger.jsonl")
        self.assertTrue(cost.record(entry("2026-11-24T10:00:00", "a"), path))
        cost.record(entry("2026-11-25T10:00:00", "b"), path)
        open(path, "a").write("not json\n")
        self.assertEqual(len(cost.load(path)), 2)
        self.assertEqual([r["project"] for r in cost.load(path, project="b")], ["b"])
        self.assertEqual(len(cost.load(path, since="2026-11-25")), 1)
        self.assertEqual(cost.load(os.path.join(self.d, "none.jsonl")), [])
        self.assertFalse(cost.record({"x": 1}, os.path.join(self.d, "no", "dir", "l.jsonl")))  # збій запису не кидає виняток

    def test_summarize(self):
        s = cost.summarize([entry("2026-11-24T10:00:00", "a", 4, 1000), entry("2026-11-25T10:00:00", "a", 6, 2000), entry("2026-11-25T11:00:00", "b", 11, 500, usd=0.5)])
        self.assertEqual((s["totals"]["runs"], s["totals"]["minutes"], s["totals"]["tokens"], s["totals"]["usd"]), (3, 21.0, 3500, 0.5))
        self.assertEqual([d["date"] for d in s["days"]], ["2026-11-24", "2026-11-25"])
        self.assertEqual(s["projects"][0]["project"], "b")
        self.assertEqual(s["phases"]["claude"], 360.0)

    def test_budgets_warn_stop_and_gate(self):
        rows = [entry("2026-11-25T09:00:00", minutes=30, tokens=900), entry("2026-11-25T10:00:00", minutes=30, tokens=900)]
        cfg = {"cost_budget_daily_minutes": 100, "cost_budget_daily_tokens": 1800, "cost_budget_daily_runs": 0}
        st = cost.budget_status(cfg, rows, NOW)
        self.assertEqual(st["level"], "stop")  # токени 100%
        items = {i["key"]: i for i in st["items"]}
        self.assertEqual(items["cost_budget_daily_minutes"]["level"], "ok")
        self.assertNotIn("cost_budget_daily_runs", items)  # 0 = вимкнено
        self.assertEqual(cost.gate(cfg, rows, NOW)[0], False)
        self.assertEqual(cost.gate(dict(cfg, cost_enforce=False), rows, NOW)[0], True)  # лише попередження
        self.assertEqual(cost.budget_status({"cost_budget_daily_minutes": 70}, rows, NOW)["level"], "warn")
        self.assertEqual(cost.budget_status({}, rows, NOW)["level"], "ok")
        self.assertTrue(cost.gate({}, [], NOW)[0])

    def test_budget_counts_only_today_and_week(self):
        rows = [entry("2026-11-24T23:00:00", tokens=5000), entry("2026-11-10T10:00:00", tokens=5000)]
        st = cost.budget_status({"cost_budget_daily_tokens": 1000, "cost_budget_weekly_tokens": 4000}, rows, NOW)
        items = {i["key"]: i for i in st["items"]}
        self.assertEqual(items["cost_budget_daily_tokens"]["used"], 0)
        self.assertEqual(items["cost_budget_weekly_tokens"]["used"], 5000)

    def test_fmt_tokens(self):
        self.assertEqual((cost.fmt_tokens(950), cost.fmt_tokens(12_500), cost.fmt_tokens(2_300_000)), ("950", "12.5 тис", "2.3 млн"))


def results_doc(run, statuses, bugs=0):
    res = []
    for i, st in enumerate(statuses):
        res.append({"plan_id": "TP-SMK-%08x" % i, "title": "Кейс %d" % i, "page": "/p%d" % i, "category": "smoke", "priority": "P%d" % (i % 4), "status": st,
                    "failure_reason": "причина" if st == "failed" else "", "expected": ["очікування"], "actual": "факт", "assertions": [], "steps_completed": ["крок"],
                    "console_errors": [], "network_errors": [], "screenshot": None, "duration_ms": 1200})
    counts = {s: statuses.count(s) for s in dashboard.STATUSES}
    return {"run_id": run, "started": "2026-11-25T10:00:00", "finished": "2026-11-25T10:03:20", "plan": {"generated": "x", "crawl_id": "c"},
            "counts": {"total": len(statuses), "by_status": counts, "by_priority": {p: {s: 0 for s in dashboard.STATUSES} for p in dashboard.PRIORITIES}, "by_failure_class": {}}, "results": res}


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.proj = os.path.join(self.root, "projects", "demo")
        os.makedirs(os.path.join(self.proj, "assertions"))

    def put_run(self, run, statuses, **kw):
        d = os.path.join(self.proj, "assertions", run)
        os.makedirs(d)
        json.dump(results_doc(run, statuses), open(os.path.join(d, "results.json"), "w"), ensure_ascii=False)
        for name, data in kw.items():
            json.dump(data, open(os.path.join(d, name + ".json"), "w"), ensure_ascii=False)

    def test_empty_project_renders_without_errors(self):
        res = dashboard.build(self.root, {"projects": [{"name": "demo", "url": "https://x.test"}]})
        page = open(res["projects"]["demo"], encoding="utf-8").read()
        self.assertIn("Поки немає результатів", page)
        self.assertTrue(os.path.exists(res["index"]))

    def test_health_and_kpis(self):
        self.put_run("2026-11-25_100000", ["passed"] * 8 + ["failed", "skipped"])
        D = dashboard.collect(self.proj, {"url": "https://x.test"}, [])
        H = dashboard.health(D)
        self.assertEqual((H["pass_rate"], H["executed"]), (89, 9))
        self.assertGreaterEqual(H["score"], 70)
        self.assertLessEqual(H["score"], 100)
        self.assertIsNone(dashboard.health({"latest": None}))
        self.assertEqual((dashboard.level(90), dashboard.level(70), dashboard.level(40)), ("ok", "warn", "fail"))

    def test_confirmed_bugs_lower_health(self):
        self.put_run("2026-11-25_100000", ["passed"] * 9 + ["failed"], bugs={"bugs": [{"severity": "critical", "title": "x"}] * 2, "doubtful_bugs": []})
        with_bugs = dashboard.health(dashboard.collect(self.proj, {}, []))["score"]
        shutil.rmtree(self.proj)
        os.makedirs(os.path.join(self.proj, "assertions"))
        self.put_run("2026-11-25_100000", ["passed"] * 9 + ["failed"])
        self.assertLess(with_bugs, dashboard.health(dashboard.collect(self.proj, {}, []))["score"])

    def test_hostile_site_text_is_escaped_everywhere(self):  # XSS: назви сторінок і причини падінь приходять із сайтів
        evil = '<script>alert("x")</script><img src=x onerror=alert(1)>'
        doc = results_doc("2026-11-25_100000", ["failed", "passed"])
        doc["results"][0].update(title=evil, page=evil, failure_reason=evil, actual=evil, console_errors=[evil], network_errors=[evil], steps_completed=[evil])
        os.makedirs(os.path.join(self.proj, "assertions", "2026-11-25_100000"))
        json.dump(doc, open(os.path.join(self.proj, "assertions", "2026-11-25_100000", "results.json"), "w"), ensure_ascii=False)
        json.dump({"bugs": [{"id": evil, "severity": "major", "title": evil, "expected": evil, "actual": evil, "steps": [evil], "result_id": evil, "evidence": [evil], "status": "new"}],
                   "doubtful_bugs": []}, open(os.path.join(self.proj, "assertions", "2026-11-25_100000", "bugs.json"), "w"), ensure_ascii=False)
        json.dump({"pages": [{"path": evil, "kind": evil, "title": evil, "status": 200, "forms": [], "tables": [], "buttons": []}], "complete": True, "stop_reason": evil, "authenticated": False},
                  open(os.path.join(self.proj, "site-map.json"), "w"), ensure_ascii=False)
        res = dashboard.build(self.root, {"projects": [{"name": "demo", "url": evil}]})
        page = open(res["projects"]["demo"], encoding="utf-8").read() + open(res["index"], encoding="utf-8").read()
        self.assertNotIn("<script>alert", page)
        self.assertNotIn("<img src=x", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(page.count("<script>"), 2)  # лише наші власні скрипти (проєкт і зведення)

    def test_page_is_self_contained(self):
        self.put_run("2026-11-25_100000", ["passed", "failed"])
        page = open(dashboard.build(self.root, {})["projects"]["demo"], encoding="utf-8").read()
        for bad in ("http://", "https://cdn", "<link ", "src=\"http"):
            self.assertNotIn(bad, page)
        for part in ("<style>", 'id="t-overview"', 'id="t-bugs"', 'id="t-results"', 'id="t-cost"', 'id="t-history"', "prefers-color-scheme", 'id="theme"'):
            self.assertIn(part, page)

    def test_trend_and_labels(self):
        for i in range(3):
            self.put_run("2026-11-2%d_100000" % (3 + i), ["passed"] * (i + 1) + ["failed"])
        D = dashboard.collect(self.proj, {}, [])
        page = dashboard.render_project(D)
        self.assertIn("23.11", page)
        self.assertEqual(dashboard._run_labels([{"run_id": "2026-11-25_145123"}, {"run_id": "2026-11-25_150000"}]), ["14:51", "15:00"])
        self.assertIn("polyline", dashboard.line_chart([("a", [1, 2, 3], "l-ok")], ["a", "b", "c"]))
        self.assertIn("Даних поки немає", dashboard.line_chart([], []))

    def test_cost_tab_with_ledger_budgets_and_missing_tokens(self):
        self.put_run("2026-11-25_100000", ["passed"])
        rows = [entry("2026-11-25T10:00:00", "demo", 4, 1200, usage_delta={"five_hour": 3}), entry("2026-11-24T10:00:00", "demo", 6, 0)]
        rows[1]["tokens"] = None
        D = dashboard.collect(self.proj, {}, rows)
        page = dashboard.render_project(D, {"cost_budget_daily_runs": 5}, {"windows": {"five_hour": {"pct": 50, "resets_at": 1795616400}}})
        for part in ("Токенів", "Бюджети й ліміти", "Прогонів сьогодні", "Ліміт підписки: Вікно 5 годин", "~3%"):
            self.assertIn(part, page)
        self.assertIn("Токени не визначено", dashboard.tab_cost(dashboard.collect(self.proj, {}, [dict(rows[1])]), {}, None))

    def test_index_links_projects_and_shows_empty_cost(self):
        self.put_run("2026-11-25_100000", ["passed", "failed"])
        res = dashboard.build(self.root, {"projects": [{"name": "demo", "url": "https://x.test"}]})
        idx = open(res["index"], encoding="utf-8").read()
        self.assertIn("../projects/demo/dashboard.html", idx)
        self.assertIn("Журнал вартості порожній", idx)

    def test_evidence_links_are_relative(self):
        self.put_run("2026-11-25_100000", ["failed"])
        data = json.load(open(os.path.join(self.proj, "assertions", "2026-11-25_100000", "results.json")))
        data["results"][0]["screenshot"] = "screenshots/TP-SMK-00000000.png"
        json.dump(data, open(os.path.join(self.proj, "assertions", "2026-11-25_100000", "results.json"), "w"))
        page = dashboard.render_project(dashboard.collect(self.proj, {}, []))
        self.assertIn('href="assertions/2026-11-25_100000/screenshots/TP-SMK-00000000.png"', page)


class WiringTests(unittest.TestCase):
    def test_watcher_hooks(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "tools", "watcher.py"), encoding="utf-8") as f:
            src = f.read()
        for part in ("cost.Phases()", 'PH.time("explorer"', 'PH.time("asserter"', 'PH.add("claude"', "record_cost(", "build_dashboard(cfg)", "cost.gate(cfg)", '"--dashboard"', '"--cost"'):
            self.assertIn(part, src)

    def test_config_example(self):
        with open(os.path.join(os.path.dirname(__file__), "..", "config.example.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        self.assertEqual((cfg["dashboard_enabled"], cfg["cost_enforce"], cfg["cost_budget_daily_runs"]), (True, True, 0))


if __name__ == "__main__":
    unittest.main()
