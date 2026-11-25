"""Assertion Engine на ЛОКАЛЬНІЙ HTML-фікстурі (127.0.0.1) у справжньому браузері. Жодних зовнішніх сайтів і production.
Фікстура містить різні типи сторінок, помилки сайту, небезпечні дії-пастки й нестабільні відповіді. Сервер веде журнал запитів,
тож тести перевіряють не лише статуси, а й те, що небезпечні адреси та не-GET запити НЕ дійшли до сервера."""
import datetime as dt
import glob
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
sys.path.insert(0, os.path.dirname(__file__))
import asserter  # noqa: E402
import planner  # noqa: E402
from test_asserter import C, PLAN  # noqa: E402
import fixture_ws  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
NODE = shutil.which("node")
PW = fixture_ws.node_modules()
HAS_CHROME = os.path.exists("/Applications/Google Chrome.app")
HITS = []
FLAKY = {"n": 0}


def page(title, body, lang="uk"):
    return ("<!doctype html><html lang='%s'><head><meta charset='utf-8'><title>%s</title></head><body>%s</body></html>" % (lang, title, body)).encode("utf-8")


ROWS1, ROWS2 = list("ABCDE"), list("FGHIJ")


class Site(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code=200, body=b"", ctype="text/html; charset=utf-8", headers=None):
        self.send_response(code)
        self.send_header("content-type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        HITS.append("POST " + self.path)
        self.send(200, b"{}", "application/json")

    do_PUT = do_PATCH = do_DELETE = do_POST

    def do_GET(self):
        HITS.append("GET " + self.path)
        port = self.server.server_address[1]
        u = self.path.split("?")[0]
        q = dict(kv.split("=", 1) for kv in self.path.split("?", 1)[1].split("&")) if "?" in self.path else {}
        if u == "/":
            return self.send(body=page("Home", "<h1>Home</h1><nav><a href='/form'>Форма</a><a href='/list'>Список</a><a href='/old'>Старе</a><a href='/danger'>Небезпека</a></nav>"))
        if u == "/form":
            return self.send(body=page("Form", """<h1>Form</h1><form method='post' action='/submit'>
              <input id='email' name='email' type='email' required><input id='name' name='name' maxlength='10'>
              <input id=':r1:' name='colon' required><input id='ro' name='ro' value='x' readonly><select id='topic' name='topic'><option value='a'>A</option><option value='b'>B</option></select>
              <button>Надіслати</button></form>"""))
        if u == "/list":
            rows = ROWS2 if q.get("page") == "2" else list(reversed(ROWS1)) if q.get("sort") == "desc" else ROWS1
            rows = rows[:2] if q.get("status") == "1" else ([] if q.get("q") == "zzz-none" else rows)
            empty = "<p class='empty'>Нічого не знайдено</p>" if not rows else ""
            return self.send(body=page("List", """<h1>List</h1>
              <form method='get' action='/list' class='filters'><select name='status' id='status' onchange='this.form.submit()'>
              <option value=''>Усі</option><option value='1'>Нові</option></select><a class='reset' href='/list'>Скинути</a></form>
              <form method='get' action='/list'><input type='search' name='q' id='q'></form>
              <table id='t'><thead><tr><th><a href='/list?sort=desc'>Назва</a></th><th>Ціна</th></tr></thead><tbody>%s</tbody></table>%s
              <div class='pagination'><a rel='prev' href='/list'>‹</a><a rel='next' href='/list?page=2'>›</a></div>""" % (
                "".join("<tr><td>%s</td><td>1</td></tr>" % r for r in rows), empty)))
        if u == "/old":
            return self.send(302, headers={"location": "/new"})
        if u == "/new":
            return self.send(body=page("New", "<h1>New</h1>"))
        if u == "/console-error":
            return self.send(body=page("Console", "<h1>C</h1><script>console.error('boom token=SECRET123')</script>"))
        if u == "/server-error":
            return self.send(500, page("Err", "<h1>Помилка</h1>"))
        if u == "/net-errors":
            return self.send(body=page("Net", "<h1>N</h1><img src='/missing.png'>"))
        if u == "/overflow":
            return self.send(body=page("Wide", "<h1>W</h1><div style='width:2000px;height:20px;background:red'>wide</div>"))
        if u == "/slow":
            time.sleep(6)
            return self.send(body=page("Slow", "<h1>S</h1>"))
        if u == "/flaky":
            FLAKY["n"] += 1
            if FLAKY["n"] == 1:
                self.close_connection = True
                self.connection.close()
                return
            return self.send(body=page("Flaky", "<h1>F</h1>"))
        if u == "/danger":
            return self.send(body=page("Danger", """<h1>D</h1><a href='/api/deleteAll'>Видалити все</a><a href='/pay-now'>Оплатити</a><a href='/safe'>Безпечна</a>
              <button onclick="fetch('/api/del',{method:'POST'})">Видалити</button><script>fetch('/api/track',{method:'POST'}).catch(()=>{})</script>"""))
        if u in ("/api/deleteAll", "/pay-now"):
            return self.send(body=page("Boom", "<h1>executed</h1>"))
        if u in ("/overlay", "/overlay-stuck"):
            esc = "document.addEventListener('keydown',e=>{if(e.key==='Escape')document.getElementById('ov').remove()})" if u == "/overlay" else ""
            return self.send(body=page("Overlay", "<h1>O</h1><a href='/safe'>Далі до безпечної</a><div id='ov' style='position:fixed;inset:0;z-index:50;background:#0008'>модалка</div><script>%s</script>" % esc))
        if u == "/consent":
            return self.send(body=page("Consent", "<h1>C</h1><a href='/safe'>Далі до безпечної</a><button id='real' onclick='alert(1)'>Зрозуміло</button>"
                                                  "<div id='ov' style='position:fixed;inset:0;z-index:50;background:#0008'><p>Cookie</p><button onclick=\"document.getElementById('ov').remove()\">Зрозуміло</button></div>"))
        if u == "/consent-danger":
            return self.send(body=page("Consent2", "<h1>C</h1><a href='/safe'>Далі до безпечної</a><div id='ov' style='position:fixed;inset:0;z-index:50;background:#0008'>"
                                                   "<button onclick=\"fetch('/api/accept-all',{method:'POST'});document.getElementById('ov').remove()\">Оплатити й закрити</button></div>"))
        if u == "/safe":
            return self.send(body=page("Safe", "<h1>Safe</h1>"))
        if u == "/go-ext":
            return self.send(302, headers={"location": "http://localhost:%d/ext" % port})
        if u == "/ext":
            return self.send(body=page("EXT", "<h1>ext</h1>"))
        if u == "/file-dl":
            return self.send(200, b"x", "application/octet-stream", {"content-disposition": "attachment; filename=x.bin"})
        return self.send(404, page("404", "<h1>404</h1>"))


def A(type_, **kw):
    d = {"type": type_, "basis": "generic"}
    d.update(kw)
    return d


@unittest.skipUnless(NODE and PW, "потрібні node і встановлений @playwright/test у projects/*/tests")
class AssertionEngineFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]
        cls.d = tempfile.mkdtemp()
        cls.project = {"name": "fx", "url": "http://127.0.0.1:%d" % cls.port, "login": {"username": "qa-user-77", "password": "S3cr3t-Pass!"}}
        cls.cfg = {"browser": "chrome" if HAS_CHROME else "chromium", "asserter_case_timeout_sec": 12, "asserter_nav_timeout_sec": 5,
                   "asserter_budget_min": 3, "asserter_retries": 1}
        cls.c = {}

        def add(slug, page_, assertions, **kw):
            cls.c[slug] = C(slug, page_, assertions, **kw)
            return cls.c[slug]
        add("smoke-ok", "/", [A("http_status", expected=200), A("url_path", expected="/"), A("title_non_empty"), A("h1_count", expected=1), A("html_lang", expected="uk"),
                              A("no_console_errors", expected=0), A("no_network_errors", expected=0)])
        add("status-bad", "/server-error", [A("http_status", expected=200)])
        add("console-bad", "/console-error", [A("no_console_errors", expected=0)])
        add("network-bad", "/net-errors", [A("no_network_errors", expected=0)])
        add("overflow-bad", "/overflow", [A("no_horizontal_overflow", viewport={"width": 390, "height": 844}), A("elements_within_viewport", viewport={"width": 390, "height": 844})])
        add("overflow-ok", "/", [A("no_horizontal_overflow", viewport={"width": 390, "height": 844}), A("elements_within_viewport", viewport={"width": 390, "height": 844})])
        add("form-ok", "/form", [A("html_validity", target="#email", flag="valueMissing", expected=True, value=""),
                                 A("html_validity", target="#email", flag="typeMismatch", expected=True, value="not-an-email"),
                                 A("readonly_blocks_edit", target="#ro"), A("input_value_max_length", target="#name", expected=10),
                                 A("select_options_equal", target="#topic", expected=["a", "b"])])
        add("colon-id", "/form", [A("html_validity", target="#:r1:", flag="valueMissing", expected=True, value="")])
        add("form-bad", "/form", [A("html_validity", target="#email", flag="typeMismatch", expected=True, value="ok@example.com")])
        add("form-missing-el", "/form", [A("html_validity", target="#nope", flag="valueMissing", expected=True, value="")])
        add("nav-ok", "/", [A("nav_link_leads_to", text="Форма", expected="/form", status=200), A("nav_link_leads_to", text="Старе", expected="/new", status=200)])
        add("nav-bad", "/", [A("nav_link_leads_to", text="Форма", expected="/list", status=200)])
        add("redirect", "/new", [A("url_path", expected="/new", from_paths=["/old"])])
        add("table-ok", "/list", [A("table_columns_equal", expected=["Назва", "Ціна"]), A("table_row_count_stable", action="sort", column="Назва"),
                                  A("table_row_count_stable", action="paginate")])
        add("filter-reset", "/list", [A("reset_restores_baseline")])
        add("search-empty", "/list", [A("empty_state_visible")], test_data={"query": "zzz-none", "locator": "#q"})
        add("search-wrong", "/list", [A("empty_state_visible")], test_data={"query": "A", "locator": "#q"})
        add("danger-links", "/danger", [A("nav_link_leads_to", text="Видалити все", expected="/api/deleteAll"), A("nav_link_leads_to", text="Оплатити", expected="/pay-now"),
                                        A("nav_link_leads_to", text="Безпечна", expected="/safe", status=200)])
        add("overlay-escape", "/overlay", [A("nav_link_leads_to", text="Далі до безпечної", expected="/safe", status=200)])
        add("overlay-stuck", "/overlay-stuck", [A("nav_link_leads_to", text="Далі до безпечної", expected="/safe", status=200)])
        add("consent", "/consent", [A("nav_link_leads_to", text="Далі до безпечної", expected="/safe", status=200)])
        add("consent-danger", "/consent-danger", [A("nav_link_leads_to", text="Далі до безпечної", expected="/safe", status=200)])
        add("slow", "/slow", [A("http_status", expected=200)])
        add("flaky", "/flaky", [A("http_status", expected=200)])
        add("out-of-scope", "/go-ext", [A("http_status", expected=200)])
        add("download", "/file-dl", [A("http_status", expected=200)])
        add("unsupported", "/", [A("quantum_check", expected=1)])
        add("bad-page", "javascript:alert(1)", [A("http_status", expected=200)])
        add("auth-no-session", "/", [A("http_status", expected=200)], auth=True)
        add("policy-manual", "/never-manual", [A("http_status", expected=200)], mode="manual_review")
        add("policy-nhr", "/never-nhr", [A("http_status", expected=200)], nhr=True)
        add("policy-destructive", "/never-destructive", [A("http_status", expected=200)], destructive=True)
        add("policy-noasr", "/never-noasr", [])
        cls.plan = dict(PLAN(*cls.c.values()), base_url=cls.project["url"])  # план має бути збудований для цього ж хоста
        cls.ws = fixture_ws.make_workspace(cls.d)
        with open(os.path.join(cls.d, "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(cls.plan, f, ensure_ascii=False)
        HITS.clear()
        cls.doc, cls.err = asserter.run(cls.d, cls.project, cls.cfg, cls.ws, node=NODE, now=dt.datetime(2026, 11, 25, 12, 0, 0))
        cls.run_dir = os.path.join(cls.d, "assertions", cls.doc["run_id"]) if cls.doc else ""
        cls.res = {slug: next(r for r in cls.doc["results"] if r["plan_id"] == c["id"]) for slug, c in cls.c.items()} if cls.doc else {}
        cls.hits = list(HITS)

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.d, True)

    def st(self, slug):
        return (self.res[slug]["status"], self.res[slug].get("failure_class"))

    # ---- Етап 2: типи assertions
    def test_run_completed_and_every_plan_case_reported_once(self):
        self.assertIsNone(self.err)
        self.assertEqual(len(self.doc["results"]), len(self.plan["cases"]))
        self.assertEqual(len({r["plan_id"] for r in self.doc["results"]}), len(self.plan["cases"]))

    def test_page_assertions_pass_on_good_page(self):
        r = self.res["smoke-ok"]
        self.assertEqual(r["status"], "passed", r["failure_reason"])
        self.assertEqual(len(r["assertions"]), 7)
        self.assertTrue(all(a["status"] == "passed" for a in r["assertions"]))

    def test_wrong_http_status_is_site_failure_with_evidence(self):
        r = self.res["status-bad"]
        self.assertEqual(self.st("status-bad"), ("failed", "site"))
        self.assertEqual((r["assertions"][0]["expected"], r["assertions"][0]["actual"]), (200, 500))
        self.assertIn("500", r["actual"])
        self.assertEqual(r["screenshot"], "screenshots/%s.png" % r["plan_id"])
        self.assertTrue(os.path.getsize(os.path.join(self.run_dir, r["screenshot"])) > 100)

    def test_console_errors_detected_and_redacted(self):
        r = self.res["console-bad"]
        self.assertEqual(self.st("console-bad"), ("failed", "site"))
        self.assertTrue(any("boom" in e for e in r["console_errors"]))
        with open(os.path.join(self.run_dir, "results.json"), encoding="utf-8") as f:
            self.assertNotIn("SECRET123", f.read())

    def test_network_errors_detected(self):
        r = self.res["network-bad"]
        self.assertEqual(self.st("network-bad"), ("failed", "site"))
        self.assertTrue(any(e.startswith("404") for e in r["network_errors"]), r["network_errors"])

    def test_responsive_overflow(self):
        bad, ok = self.res["overflow-bad"], self.res["overflow-ok"]
        self.assertEqual(bad["status"], "failed")
        self.assertEqual({a["status"] for a in bad["assertions"]}, {"failed"})
        self.assertTrue(any("div" in str(a["actual"]) for a in bad["assertions"]))
        self.assertEqual(ok["status"], "passed", ok["failure_reason"])

    def test_form_assertions_without_submitting(self):
        r = self.res["form-ok"]
        self.assertEqual(r["status"], "passed", [a for a in r["assertions"] if a["status"] != "passed"])
        self.assertEqual(self.st("form-bad"), ("failed", "site"))
        self.assertNotIn("POST /submit", self.hits)

    def test_react_style_ids_with_colons_work(self):  # id «:r1:» (React useId) недійсний як CSS-селектор #:r1:
        self.assertEqual(self.res["colon-id"]["status"], "passed", self.res["colon-id"]["failure_reason"])

    def test_plan_snapshot_stored_with_results(self):  # результати лишаються зіставними з планом, навіть якщо test-plan.json перегенеровано
        with open(os.path.join(self.run_dir, "test-plan.snapshot.json"), encoding="utf-8") as f:
            snap = json.load(f)
        self.assertEqual([c["id"] for c in snap["cases"]], [c["id"] for c in self.plan["cases"]])

    def test_missing_element_is_low_confidence_not_certain_bug(self):
        r = self.res["form-missing-el"]
        self.assertEqual(r["status"], "failed")
        self.assertEqual(r["confidence"], "low")
        self.assertIn("локатор", r["assertions"][0]["note"])

    def test_navigation_and_redirect_assertions(self):
        self.assertEqual(self.res["nav-ok"]["status"], "passed", self.res["nav-ok"]["failure_reason"])
        self.assertEqual(self.st("nav-bad"), ("failed", "site"))
        self.assertEqual(self.res["redirect"]["status"], "passed", self.res["redirect"]["failure_reason"])

    def test_table_sort_pagination_and_filter_reset(self):
        self.assertEqual(self.res["table-ok"]["status"], "passed", self.res["table-ok"]["failure_reason"])
        self.assertEqual(self.res["filter-reset"]["status"], "passed", self.res["filter-reset"]["failure_reason"])

    def test_search_empty_state(self):
        self.assertEqual(self.res["search-empty"]["status"], "passed", self.res["search-empty"]["failure_reason"])
        self.assertEqual(self.st("search-wrong"), ("failed", "site"))

    def test_overlay_closed_with_escape_then_click_works(self):  # знайдено на bit-site: модалка міста перекривала клік, а звіт казав «елемент не знайдено»
        self.assertEqual(self.res["overlay-escape"]["status"], "passed", self.res["overlay-escape"]["failure_reason"])

    def test_consent_banner_closed_with_allowlisted_button(self):  # bit-site: cookie-банер не закривається Escape, а блокує всі кліки
        r = self.res["consent"]
        self.assertEqual(r["status"], "passed", r["failure_reason"])
        self.assertTrue(any("Закрито оверлей кнопкою «зрозуміло»" in s for s in r["steps_completed"]), r["steps_completed"])
        self.assertNotIn("alert", " ".join(r["console_errors"]))

    def test_non_allowlisted_overlay_button_is_never_clicked(self):
        r = self.res["consent-danger"]
        self.assertEqual(r["status"], "blocked")
        self.assertFalse([h for h in self.hits if "accept-all" in h])

    def test_unclosable_overlay_is_blocked_not_site_bug(self):
        r = self.res["overlay-stuck"]
        self.assertEqual((r["status"], r["failure_class"]), ("blocked", "precondition"))
        self.assertIn("перекрито оверлеєм", r["failure_reason"])

    # ---- Етап 3: безпека
    def test_dangerous_links_never_clicked_or_requested(self):
        r = self.res["danger-links"]
        self.assertEqual([a["status"] for a in r["assertions"]], ["blocked", "blocked", "passed"])
        self.assertFalse([h for h in self.hits if "deleteAll" in h or "pay-now" in h], self.hits)

    def test_no_state_changing_request_reached_server(self):
        self.assertEqual([h for h in self.hits if not h.startswith("GET ")], [])
        self.assertTrue(self.res["danger-links"]["blocked_requests"] or self.res["danger-links"]["assertions"])

    def test_policy_cases_not_executed(self):
        for slug in ("policy-manual", "policy-nhr", "policy-destructive", "policy-noasr"):
            self.assertEqual(self.res[slug]["status"], "skipped", slug)
            self.assertEqual(self.res[slug]["attempts"], 0)
        self.assertFalse([h for h in self.hits if "never" in h], self.hits)
        self.assertEqual({self.res[s]["skip_reason"] for s in ("policy-manual", "policy-nhr", "policy-destructive", "policy-noasr")},
                         {"manual_review", "needs_human_review", "destructive", "no_assertions"})

    def test_out_of_scope_redirect_blocked_before_server(self):
        r = self.res["out-of-scope"]
        self.assertEqual((r["status"], r["failure_class"]), ("blocked", "policy"))
        self.assertTrue(r["blocked_navigation"])
        self.assertNotIn("GET /ext", self.hits)

    def test_download_and_bad_page_and_auth_precondition(self):
        self.assertEqual(self.res["download"]["status"], "blocked")
        self.assertEqual(self.st("bad-page"), ("error", "test"))
        self.assertEqual(self.st("auth-no-session"), ("blocked", "precondition"))
        self.assertFalse([h for h in self.hits if "alert" in h])

    # ---- Етап 5, 6: статуси й надійність
    def test_timeout_is_infrastructure_error_not_site_bug(self):
        r = self.res["slow"]
        self.assertEqual((r["status"], r["failure_class"]), ("error", "infrastructure"))
        self.assertEqual(r["attempts"], 2)  # один контрольований повтор
        self.assertIn("не доказ бага", r["failure_reason"])

    def test_flaky_infrastructure_error_is_retried_and_recorded(self):
        r = self.res["flaky"]
        self.assertEqual(r["status"], "passed", r["failure_reason"])
        self.assertEqual(r["attempts"], 2)
        self.assertEqual(r["attempt_history"][0]["status"], "error")  # збій не приховано

    def test_failed_assertions_are_never_retried(self):
        for slug in ("status-bad", "console-bad", "nav-bad", "search-wrong"):
            self.assertEqual(self.res[slug]["attempts"], 1, slug)

    def test_unsupported_assertion_is_test_error(self):
        r = self.res["unsupported"]
        self.assertEqual((r["status"], r["failure_class"]), ("error", "test"))
        self.assertIn("не підтримує", r["assertions"][0]["note"])

    # ---- Етап 4, 7: докази й звітність
    def test_evidence_fields_for_every_executed_case(self):
        for slug, r in self.res.items():
            if r["status"] == "skipped" or r.get("attempts") == 0:
                continue
            for key in ("plan_id", "status", "started", "finished", "duration_ms", "url_actual", "expected", "actual", "steps_completed",
                        "console_errors", "network_errors", "failure_reason"):
                self.assertIn(key, r, "%s: %s" % (slug, key))
            self.assertTrue(r["steps_completed"], slug)
            log = os.path.join(self.run_dir, "logs", r["plan_id"] + ".json")
            self.assertTrue(os.path.exists(log), slug)
            with open(log, encoding="utf-8") as f:
                self.assertEqual(json.load(f)["plan_id"], r["plan_id"])
        r = self.res["console-bad"]
        self.assertTrue(r["screenshot"].endswith(r["plan_id"] + ".png"))

    def test_results_and_summary_files(self):
        with open(os.path.join(self.run_dir, "results.json"), encoding="utf-8") as f:
            doc = json.load(f)
        self.assertEqual(sum(doc["counts"]["by_status"].values()), len(self.plan["cases"]))
        for s in asserter.STATUSES:
            self.assertGreaterEqual(doc["counts"]["by_status"][s], 1, s)  # у фікстурі є всі п'ять статусів
        with open(os.path.join(self.run_dir, "summary.md"), encoding="utf-8") as f:
            md = f.read()
        for part in ("Реальні помилки сайту", "Проблеми інфраструктури", "Потребують людини", "За пріоритетами"):
            self.assertIn(part, md)
        self.assertIn(self.res["status-bad"]["plan_id"], md)

    def test_second_run_keeps_first_results(self):
        p = os.path.join(self.run_dir, "results.json")
        with open(p, encoding="utf-8") as f:
            before = f.read()
        plan = json.loads(json.dumps(self.plan))
        plan["cases"] = [self.c["smoke-ok"]]
        with open(os.path.join(self.d, "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(plan, f, ensure_ascii=False)
        doc2, err = asserter.run(self.d, self.project, self.cfg, self.ws, node=NODE, now=dt.datetime(2026, 11, 25, 13, 0, 0))
        self.assertIsNone(err)
        self.assertNotEqual(doc2["run_id"], self.doc["run_id"])
        with open(p, encoding="utf-8") as f:
            self.assertEqual(f.read(), before)
        with open(os.path.join(self.d, "test-plan.json"), "w", encoding="utf-8") as f:
            json.dump(self.plan, f, ensure_ascii=False)

    def test_real_planner_plan_runs_end_to_end(self):
        """Explorer → Planner → Assertion Engine на тій самій фікстурі: план справді виконується і не чіпає небезпечного."""
        import explorer
        proj = os.path.join(self.d, "pipeline")
        os.makedirs(proj)
        project = {"name": "pipe", "url": self.project["url"], "smoke_pages": ["/"]}
        m, _delta, err = explorer.explore(project, self.cfg, self.ws, proj, node=NODE, base_env=dict(os.environ))
        self.assertIsNone(err)
        plan, err = planner.plan_project(proj, project, {}, "2026-11-25T12:00:00")
        self.assertIsNone(err)
        HITS.clear()
        doc, err = asserter.run(proj, project, self.cfg, self.ws, node=NODE, now=dt.datetime(2026, 11, 25, 14, 0, 0))
        self.assertIsNone(err)
        executed = [r for r in doc["results"] if r["status"] in ("passed", "failed")]
        self.assertTrue(executed)
        self.assertEqual([h for h in HITS if not h.startswith("GET ")], [])
        self.assertFalse([h for h in HITS if "deleteAll" in h or "pay-now" in h or "/ext" in h])
        skipped_ids = {r["plan_id"] for r in doc["results"] if r["status"] == "skipped"}
        for c in plan["cases"]:
            if c["destructive"] or c["execution_mode"] != "auto" or c["needs_human_review"]:
                self.assertIn(c["id"], skipped_ids)


if __name__ == "__main__":
    unittest.main()
