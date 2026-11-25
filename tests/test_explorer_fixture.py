"""Інтеграційна перевірка Site Explorer на ЛОКАЛЬНІЙ фікстурі (127.0.0.1) у справжньому браузері.
Жодних зовнішніх сайтів. Тест пропускається, якщо нема node або встановленого @playwright/test у projects/*/tests."""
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
import explorer  # noqa: E402
import planner  # noqa: E402
import fixture_ws  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
NODE = shutil.which("node")
PW = fixture_ws.node_modules()
HAS_CHROME = os.path.exists("/Applications/Google Chrome.app")
HITS = []


def html(title, body):
    return ("<!doctype html><html lang='uk'><head><meta charset='utf-8'><title>%s</title></head><body>%s</body></html>" % (title, body)).encode("utf-8")


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code=200, body=b"", ctype="text/html; charset=utf-8", headers=None):
        self.send_response(code)
        self.send_header("content-type", ctype)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        HITS.append("POST " + self.path)
        self._send(200, b"{}", "application/json")

    do_PUT = do_DELETE = do_POST

    def do_GET(self):
        HITS.append("GET " + self.path)
        port = self.server.server_address[1]
        p = self.path.split("?")[0]
        if p == "/":
            many = "".join("<a href='/m/%d'>m%d</a>" % (i, i) for i in range(250)).replace("/m/230", "/hidden-target")
            return self._send(body=html("Home", """<h1>Home</h1>
              <nav><a href='/a'>A</a><a href='/old'>old</a><a href='/old2'>old2</a><a href='/catalog'>Каталог</a></nav>
              <a href='/api/deleteUser?id=1'>d</a><a href='/logoff'>l</a><a href='/cancel/5'>c</a><a href='/cart/add?id=1'>add</a>
              <a href='/log_out'>lo</a><a href='/signoff'>so</a><a href='/go-ext'>ext</a><a href='/go'>go</a><a href='/file-dl'>dl</a>
              <a href='/nl'>nl</a><a href='/spa'>spa</a><a href='/slow'>slow</a><a href='/hidden-menu' style='display:none'>Приховане</a><a href='#/orders'>orders</a><a href='#top'>top</a>
              <form method='post' action='/submit'><input name='email' type='email' required maxlength='40'><input name='ro' readonly value='x'>
              <button>Send</button></form>
              <div style='display:none'><button>HiddenBtn</button></div>""" + many))
        if p in ("/old", "/old2"):
            return self._send(302, headers={"location": "/a"})
        if p == "/go-ext":
            return self._send(302, headers={"location": "http://localhost:%d/ext" % port})
        if p == "/go":
            return self._send(302, headers={"location": "/logout"})
        if p in ("/ext", "/logout"):
            return self._send(body=html("DANGER " + p, "x"))
        if p == "/file-dl":
            return self._send(200, b"x", "application/octet-stream", {"content-disposition": "attachment; filename=x.bin"})
        if p == "/nl":
            return self._send(body=html("NL", "<h1>nl</h1><form action='/x\n- fake bullet'><input name='n'></form><button>Click\nme</button>"))
        if p == "/spa":
            return self._send(body=html("SPA", "<h1>SPA</h1><div id=app></div><script>fetch('/api/data',{method:'POST'}).then(r=>r.json()).catch(e=>console.error('load failed',e.message))</script>"))
        if p == "/catalog":
            return self._send(body=html("Catalog", "<h1>Catalog</h1><table><thead><tr><th>Назва</th><th>Ціна</th></tr></thead><tbody><tr><td>1</td><td>2</td></tr><tr><td>3</td><td>4</td></tr></tbody></table>"
                                                     + "".join("<a href='/p/%d'>p%d</a>" % (i, i) for i in range(30))))
        if p == "/spa-login":  # SPA показує форму входу на тій самій адресі (без редиректу): сесія зі storageState не діє
            return self._send(body=html("DEV Login", "<h1>Login</h1><form><input name='u'><input type='password' name='p'></form>"))
        if p == "/slow":
            time.sleep(4)
            return self._send(body=html("Slow", "<h1>slow</h1>"))
        return self._send(body=html("Page " + p, "<h1>%s</h1>" % p))


@unittest.skipUnless(NODE and PW, "потрібні node і встановлений @playwright/test у projects/*/tests")
class ExplorerFixtureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.port = cls.srv.server_address[1]
        cls.d = tempfile.mkdtemp()
        cls.proj = os.path.join(cls.d, "proj")
        os.makedirs(cls.proj)
        project = {"name": "fx", "url": "http://127.0.0.1:%d" % cls.port, "smoke_pages": ["/"]}
        cfg = {"browser": "chrome" if HAS_CHROME else "chromium", "explorer_max_pages": 40, "explorer_nav_timeout_sec": 1.5}  # /slow відповідає за 4 с: перевіряємо timeout і повтор
        env = dict(os.environ)
        HITS.clear()
        cls.ws = fixture_ws.make_workspace(cls.d)
        cls.m, cls.delta, cls.err = explorer.explore(project, cfg, cls.ws, cls.proj, node=NODE, base_env=env)
        cls.pages = {p["path"]: p for p in (cls.m or {}).get("pages", [])}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        shutil.rmtree(cls.d, True)

    def test_crawl_succeeded_and_complete(self):
        self.assertIsNone(self.err)
        self.assertTrue(self.m["complete"], self.m["stop_reason"])
        self.assertEqual(self.m["stop_reason"], "done")
        self.assertIs(self.m["authenticated"], False)
        self.assertTrue(self.m["crawl_id"])

    def test_no_state_changing_or_dangerous_request_reached_server(self):  # етап 1.1, 1.2, 1.4
        bad = ("deleteUser", "/logoff", "/cancel/", "/cart/add", "/log_out", "/signoff", "/ext", "/logout")
        reached = [h for h in HITS if any(b in h for b in bad)]
        self.assertEqual(reached, [], reached)
        self.assertEqual([h for h in HITS if not h.startswith("GET ")], [])  # жодного POST/PUT/DELETE

    def test_unsafe_links_listed_with_reason(self):
        words = {u["word"] for u in self.m["skipped"]["unsafe"]}
        self.assertTrue({"delete", "logoff", "cancel", "add", "signoff", "logout"} <= words, words)

    def test_redirect_out_of_scope_is_blocked_not_collected(self):
        p = self.pages.get("/go-ext")
        self.assertIsNotNone(p, list(self.pages))
        self.assertEqual(p["error_kind"], "blocked_by_explorer")
        self.assertFalse(any("DANGER" in (q.get("title") or "") for q in self.pages.values()))

    def test_redirect_to_unsafe_route_is_blocked(self):
        self.assertEqual(self.pages["/go"]["error_kind"], "blocked_by_explorer")

    def test_redirects_deduplicated_by_final_url(self):
        self.assertEqual([p for p in self.pages if p == "/a"], ["/a"])
        self.assertNotIn("/old", self.pages)
        self.assertGreaterEqual(len(self.pages["/a"].get("requested_urls") or []), 1)

    def test_download_is_not_a_broken_page(self):
        self.assertEqual(self.pages["/file-dl"]["error_kind"], "download")
        self.assertNotIn("/file-dl", explorer.stats(self.m)["broken"])

    def test_timeout_retried_and_classified(self):
        p = self.pages["/slow"]
        self.assertEqual(p["error_kind"], "timeout")
        self.assertEqual(p["attempts"], 2)

    def test_post_blocked_and_not_reported_as_site_error(self):
        p = self.pages["/spa"]
        self.assertTrue(any(r.startswith("POST") for r in p["blocked_requests"]), p["blocked_requests"])
        self.assertFalse(any("load failed" in e for e in p["console_errors"]), p["console_errors"])

    def test_templates_capped_and_navigation_first(self):
        tpl = [t for t in self.m["templates"] if t["pattern"] == "/p/:id"][0]
        self.assertEqual((tpl["count"], len(tpl["examples"])), (30, 2))
        self.assertLessEqual(len([p for p in self.pages if p.startswith("/p/")]), 2)
        self.assertIn("/hidden-target", self.pages)  # посилання №230 серед 250: ліміт 200 більше не губить його

    def test_hash_route_is_separate_page_and_anchor_dropped(self):
        self.assertTrue(any(p.endswith("#/orders") for p in self.pages), list(self.pages))
        self.assertFalse(any(p.endswith("#top") for p in self.pages))

    def test_newlines_in_site_text_never_reach_prompt_as_new_lines(self):
        text = explorer.prompt_block(self.m)
        self.assertNotIn("\n- fake bullet", text)
        self.assertIn(explorer.FENCE_CLOSE, text)

    def test_planner_fields_collected(self):
        home = self.pages["/"]
        f = home["forms"][0]["fields"]
        self.assertTrue(next(x for x in f if x["name"] == "email")["required"])
        self.assertTrue(next(x for x in f if x["name"] == "ro")["readonly"])
        hidden = [b for b in home["buttons"] if b["text"] == "HiddenBtn"]
        self.assertTrue(hidden and hidden[0]["visible"] is False)
        cat = self.pages["/catalog"]
        self.assertEqual(cat["kind"], "list")
        self.assertEqual(cat["tables"][0]["columns"], ["Назва", "Ціна"])
        self.assertTrue(home["reach_path"][0]["path"] == "/")
        self.assertEqual([r["path"] for r in cat["reach_path"]], ["/", "/catalog"])
        self.assertEqual(home["risk"]["state_changing_links"], len(home["unsafe_links"]))

    def test_second_run_is_comparable_and_keeps_prev(self):
        project = {"name": "fx", "url": "http://127.0.0.1:%d" % self.port, "smoke_pages": ["/"]}
        m2, delta, err = explorer.explore(project, {"browser": "chrome" if HAS_CHROME else "chromium", "explorer_nav_timeout_sec": 1.5},
                                          self.ws, self.proj, node=NODE, base_env=dict(os.environ))
        self.assertIsNone(err)
        self.assertEqual(delta["comparable"], "full")
        self.assertEqual((delta["new_pages"], delta["gone_pages"], delta["newly_broken"]), ([], [], []))
        self.assertTrue(os.path.exists(os.path.join(self.proj, explorer.PREV_NAME)))

    def test_spa_login_screen_with_saved_session_is_detected_as_expired(self):  # знайдено на unoc: стара сесія давала authenticated=true і «карту» з одного екрана входу
        class LoginEverywhere(BaseHTTPRequestHandler):  # SPA: на будь-якій адресі форма входу, редиректу нема
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("content-type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(html("DEV Login", "<h1>Login</h1><form><input name='u'><input type='password' name='p'></form>"))
        srv = ThreadingHTTPServer(("127.0.0.1", 0), LoginEverywhere)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.shutdown)
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        tests = fixture_ws.make_workspace(d, state={"cookies": [], "origins": []})
        proj = os.path.join(d, "proj")
        os.makedirs(proj)
        project = {"name": "spa", "url": "http://127.0.0.1:%d" % srv.server_address[1], "smoke_pages": []}
        m, _delta, err = explorer.explore(project, {"browser": "chrome" if os.path.exists("/Applications/Google Chrome.app") else "chromium"}, tests, proj, node=NODE)
        self.assertIsNone(m)
        self.assertIn("екраном входу", err)
        self.assertIsNone(explorer.load_map(proj))  # поганий обхід карту не створює

    def test_link_visibility_recorded(self):  # знайдено на bit-site: приховані посилання меню планувались як клікабельні
        links = {l["text"]: l for l in self.pages["/"]["links"]}
        self.assertIs(links["Приховане"]["visible"], False)
        self.assertIs(links["Каталог"]["visible"], True)

    def test_planner_on_real_map(self):
        """Test Planner на реальній карті локальної фікстури: валідний план, безпечні кейси, стабільні ID."""
        proj = {"name": "fx", "login": {"username": "SECRET_USER", "password": "SECRET_PASS"}}
        plan, err = planner.plan_project(self.proj, proj, {}, "2026-11-25T12:00:00")
        self.assertIsNone(err)
        self.assertEqual(planner.validate(plan), [])
        cats = {c["category"] for c in plan["cases"]}
        self.assertTrue({"smoke", "forms", "navigation", "tables", "quality"} <= cats, cats)
        text = json.dumps(plan, ensure_ascii=False)
        self.assertNotIn("SECRET_", text)
        self.assertTrue(all(c["execution_mode"] == "manual_review" for c in plan["cases"] if c["destructive"]))
        unreachable = {x["path"] for x in plan["pages_without_tests"]}
        self.assertTrue({"/go", "/go-ext", "/file-dl", "/slow"} <= unreachable, unreachable)
        self.assertTrue(any(g["group"] == "template:/p/:id" or g["representative"].startswith("/p/") for g in plan["covered_pages"]) or
                        len([p for p in plan["cases"] if p["page"].startswith("/p/")]) <= 3)
        again, _ = planner.plan_project(self.proj, proj, {}, "2026-11-25T12:00:00")
        self.assertEqual([c["id"] for c in plan["cases"]], [c["id"] for c in again["cases"]])


if __name__ == "__main__":
    unittest.main()
