import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import store  # noqa: E402
import watcher  # noqa: E402

CFG = {"playwright_mcp_version": "0.0.85", "browser": "chrome", "restrict_agent_access": True, "claude_model": ""}


class CommandTests(unittest.TestCase):
    def test_playwright_version_is_pinned(self):
        args = watcher.mcp_config("/bin/npx", CFG, "/tmp/shots")["mcpServers"]["playwright"]["args"]
        self.assertIn("@playwright/mcp@0.0.85", args)
        self.assertFalse(any("latest" in a for a in args))

    def test_default_config_pins_version(self):
        self.assertRegex(watcher.PLAYWRIGHT_MCP_VERSION, r"^\d+\.\d+\.\d+$")

    def _flag(self, cmd, flag):
        return cmd[cmd.index(flag) + 1].split(",")

    def test_agent_cannot_read_secrets_or_write_outside_run_dir(self):
        run_dir = os.path.join(watcher.PROJECTS_DIR, "p", "reports", "r1")
        proj_dir = os.path.join(watcher.PROJECTS_DIR, "p")
        cmd = watcher.claude_command("claude", CFG, "/tmp/mcp.json", run_dir, proj_dir)
        self.assertIn("Read(/%s)" % os.path.join(proj_dir, "**"), self._flag(cmd, "--allowedTools"))
        allow, deny = self._flag(cmd, "--allowedTools"), self._flag(cmd, "--disallowedTools")
        self.assertIn("Read(/%s)" % os.path.join(watcher.ROOT, "config.json"), deny)
        self.assertIn("Read(/%s)" % os.path.join(watcher.ROOT, "state.json"), deny)
        self.assertIn("Edit(/%s)" % os.path.join(run_dir, "**"), allow)
        self.assertFalse([a for a in allow if a.startswith("Write(")])  # Claude Code: «only Edit(path) rules are matched»
        self.assertNotIn("Write", allow)  # без голого Write/Edit/Read — лише обмежені правила
        self.assertNotIn("Edit", allow)
        self.assertNotIn("Read", allow)
        self.assertNotIn("Bash", allow)
        self.assertIn("--strict-mcp-config", cmd)

    def test_restriction_can_be_disabled(self):
        cmd = watcher.claude_command("claude", dict(CFG, restrict_agent_access=False), "/m.json", "/r", "/p")
        self.assertNotIn("--disallowedTools", cmd)


class StrayTests(unittest.TestCase):
    def test_collect_strays_moves_only_new_media(self):
        d = tempfile.mkdtemp()
        dest = os.path.join(d, "reports", "r", "screenshots")
        old = os.path.join(d, "old.png")
        open(old, "w").close()
        os.utime(old, (time.time() - 3600,) * 2)
        started = time.time()
        for fn in ("TC-1.png", "page.yml", "knowledge.md"):
            open(os.path.join(d, fn), "w").close()
        watcher.collect_strays(started, d, dest)
        self.assertEqual(sorted(os.listdir(dest)), ["TC-1.png", "page.yml"])
        self.assertTrue(os.path.exists(old))  # старий файл не чіпаємо
        self.assertTrue(os.path.exists(os.path.join(d, "knowledge.md")))


class FakeTg:
    on = True
    chat = "1"

    def __init__(self, updates):
        self._updates = updates
        self.sent = []

    def updates(self, offset, wait=0):
        return [u for u in self._updates if u["update_id"] >= offset]

    def send(self, text, reply_to=None, buttons=None, keyboard=None):
        self.sent.append(text)
        self.buttons = buttons
        self.keyboard = keyboard

    def edit(self, message_id, text, buttons=None):
        self.edited = (message_id, text)
        self.edited_buttons = buttons

    def answer_callback(self, callback_id, text=""):
        self.answered = (callback_id, text)


def msg(uid, text, reply_to=None, mid=None):
    m = {"chat": {"id": 1}, "text": text, "message_id": mid or uid}
    if reply_to:
        m["reply_to_message"] = {"message_id": reply_to}
    return {"update_id": uid, "message": m}


class MenuTests(unittest.TestCase):
    def test_menu_registers_commands_for_our_chat_only(self):
        tg = watcher.Telegram({"telegram_bot_token": "123:abc", "telegram_chat_id": "42"})
        calls = []
        tg.call = lambda method, payload, timeout=30: calls.append((method, payload))
        tg.setup_menu()
        methods = [c[0] for c in calls]
        self.assertEqual(methods, ["setMyCommands", "setChatMenuButton"])
        cmds = [c["command"] for c in calls[0][1]["commands"]]
        self.assertEqual(cmds, ["menu", "test", "status", "projects", "clean", "cancel", "help"])
        self.assertEqual(calls[0][1]["scope"], {"type": "chat", "chat_id": 42})
        for c in calls[0][1]["commands"]:  # вимоги Telegram: імена a-z, опис 1-256 символів
            self.assertRegex(c["command"], r"^[a-z0-9_]{1,32}$")
            self.assertTrue(1 <= len(c["description"]) <= 256)

    def test_menu_failure_does_not_crash(self):
        tg = watcher.Telegram({"telegram_bot_token": "123:abc", "telegram_chat_id": "42"})
        tg.call = lambda *a, **k: (_ for _ in ()).throw(OSError("net down"))
        tg.setup_menu()


class ModelTests(unittest.TestCase):
    def test_stage_model_overrides_default(self):
        cfg = {"restrict_agent_access": True, "claude_model": "opus"}
        self.assertEqual(watcher.claude_command("c", cfg, "/m", "/r", "/p")[-2:], ["--model", "opus"])
        self.assertEqual(watcher.claude_command("c", cfg, "/m", "/r", "/p", model="sonnet")[-2:], ["--model", "sonnet"])
        self.assertNotIn("--model", watcher.claude_command("c", {"restrict_agent_access": True}, "/m", "/r", "/p"))


class BotProfileTests(unittest.TestCase):
    def test_applies_once_then_skips_until_changed(self):
        import botprofile
        d = tempfile.mkdtemp()
        marker, avatar = os.path.join(d, "m.json"), os.path.join(d, "a.png")
        open(avatar, "wb").write(b"png1")
        calls, photos = [], []
        call = lambda m, p: calls.append((m, p))
        self.assertTrue(botprofile.apply(call, photos.append, avatar, marker))
        names = [c[0] for c in calls]
        self.assertEqual(names.count("setMyName"), 2)  # за замовчуванням і uk
        self.assertEqual(len(photos), 1)
        for m, p in calls:
            if m == "setMyDescription":
                self.assertLessEqual(len(p["description"]), 512)
            if m == "setMyShortDescription":
                self.assertLessEqual(len(p["short_description"]), 120)
            if m == "setMyName":
                self.assertLessEqual(len(p["name"]), 64)
        n = len(calls)
        self.assertFalse(botprofile.apply(call, photos.append, avatar, marker))
        self.assertEqual(len(calls), n)
        open(avatar, "wb").write(b"png2")  # нова аватарка — застосовуємо знову
        self.assertTrue(botprofile.apply(call, photos.append, avatar, marker))

    def test_photo_failure_is_not_fatal(self):
        import botprofile
        d = tempfile.mkdtemp()
        avatar = os.path.join(d, "a.png")
        open(avatar, "wb").write(b"x")
        logs = []

        def boom(_p):
            raise OSError("404")
        self.assertTrue(botprofile.apply(lambda m, p: None, boom, avatar, os.path.join(d, "m.json"), log=lambda *a: logs.append(a)))
        self.assertIn("BotFather", logs[0][0])

    def test_bundled_avatar_exists_and_is_png(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets", "bot-avatar.png")
        self.assertEqual(open(path, "rb").read(8), b"\x89PNG\r\n\x1a\n")


class TelegramTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.mkdtemp()
        os.makedirs(os.path.join(root, "projects", "unoc"))
        self._old = (watcher.STORE, watcher.PROJECTS_DIR)
        self._usage = watcher.usage_now
        watcher.usage_now = lambda cfg, max_age=180: None  # тести не повинні робити справжній запит до Claude
        watcher.STORE = store.Store(root)
        watcher.PROJECTS_DIR = os.path.join(root, "projects")
        self.root = root
        self.jobs = store.JobQueue(os.path.join(root, "jobs.json"))
        self.cfg = {"branch": "dev", "projects": [{"name": "unoc"}]}

    def tearDown(self):
        watcher.STORE, watcher.PROJECTS_DIR = self._old
        watcher.usage_now = self._usage

    def test_reply_to_question_records_answer_and_queues_run(self):
        state = {"tg_offset": 0, "projects": {}, "questions": {"100": {"project": "unoc", "question": "Q?"}}}
        tg = FakeTg([msg(1, "можна", reply_to=100)])
        watcher.handle_telegram(self.cfg, tg, state, self.jobs)
        name, focus = self.jobs.take(0)
        self.assertEqual(name, "unoc")
        self.assertIn("Q?", focus)
        self.assertIn("можна", focus)
        with open(os.path.join(self.root, "projects", "unoc", "knowledge.md"), encoding="utf-8") as f:
            self.assertIn("можна", f.read())

    def _make_runs(self, n_clean=5, with_bugs=1):
        reports = os.path.join(self.root, "projects", "unoc", "reports")
        import json as _json
        for i in range(n_clean + with_bugs):
            d = os.path.join(reports, "2026-11-%02d_1000_x" % (i + 1))
            os.makedirs(d)
            bugs = [{"id": "B"}] if i == 0 else []
            _json.dump({"bugs": bugs}, open(os.path.join(d, "report.json"), "w"))
        return reports

    def test_clean_command_asks_for_confirmation_and_deletes_nothing(self):
        reports = self._make_runs()
        tg = FakeTg([msg(1, "/clean")])
        watcher.handle_telegram(self.cfg, tg, {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        self.assertEqual(len(os.listdir(reports)), 6)
        self.assertEqual([b[1] for b in tg.buttons[0]], ["clean:unoc", "clean:no"])
        self.assertIn("2", tg.sent[0])  # 6 прогонів - 3 найновіших - 1 з багами = 2

    def test_clean_button_deletes_only_bugfree_old_runs(self):
        reports = self._make_runs()
        tg = FakeTg([{"update_id": 1, "callback_query": {"id": "c1", "data": "clean:unoc",
                                                          "message": {"chat": {"id": 1}, "message_id": 77}}}])
        watcher.handle_telegram(self.cfg, tg, {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        left = sorted(os.listdir(reports))
        self.assertEqual(left, ["2026-11-01_1000_x", "2026-11-04_1000_x", "2026-11-05_1000_x", "2026-11-06_1000_x"])
        self.assertEqual(tg.edited[0], 77)
        self.assertIn("2", tg.edited[1])

    def test_clean_cancel_and_foreign_chat(self):
        reports = self._make_runs()
        cancel = {"update_id": 1, "callback_query": {"id": "c", "data": "clean:no", "message": {"chat": {"id": 1}, "message_id": 5}}}
        foreign = {"update_id": 2, "callback_query": {"id": "d", "data": "clean:unoc", "message": {"chat": {"id": 999}, "message_id": 6}}}
        watcher.handle_telegram(self.cfg, FakeTg([cancel, foreign]), {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        self.assertEqual(len(os.listdir(reports)), 6)

    def _report(self, bugs, cases):
        import json as _json
        d = os.path.join(self.root, "projects", "unoc", "reports", "2026-11-18_1000_a")
        os.makedirs(d)
        _json.dump({"bugs": bugs, "test_cases": cases}, open(os.path.join(d, "report.json"), "w", encoding="utf-8"), ensure_ascii=False)

    STATE = {"tg_offset": 0, "projects": {"unoc": {"last_sha": "abcdef123456"}},
             "questions": {"5": {"project": "unoc", "question": "Де кнопка?"}, "6": {"project": "other", "question": "чуже"}}}

    def test_status_overview_is_compact_with_detail_buttons(self):
        self._report([{"id": "BUG-1", "severity": "minor", "title": "Дрібниця"},
                      {"id": "BUG-2", "severity": "critical", "title": "Падає оплата"}],
                     [{"id": "TC-9", "title": "Видалення оплати", "status": "blocked"}, {"id": "TC-1", "title": "Ок", "status": "pass"}])
        text, rows = watcher.status_view(self.cfg, self.STATE, self.jobs)
        self.assertIn("🔴1", text)
        self.assertIn("Не перевірено: 1", text)
        self.assertIn("Питань без відповіді: 1", text)
        self.assertNotIn("Падає оплата", text)  # деталі лише за кнопкою
        self.assertEqual([d for _t, d in rows[0]], ["st:bugs:unoc", "st:todo:unoc", "st:qs:unoc"])
        self.assertEqual([t for t, _d in rows[0]], ["🐞 2", "⏸ 1", "❓ 1"])

    def test_detail_views(self):
        self._report([{"id": "BUG-1", "severity": "minor", "title": "Дрібниця"},
                      {"id": "BUG-2", "severity": "critical", "title": "Падає оплата", "area": "Оплати"}],
                     [{"id": "TC-9", "title": "Видалення оплати", "status": "blocked", "actual": "нема оплати"},
                      {"id": "TC-1", "title": "Ок", "status": "pass"}])
        bugs, back = watcher.detail_view("bugs", "unoc", self.STATE)
        self.assertLess(bugs.index("BUG-2"), bugs.index("BUG-1"))  # критичні вище
        self.assertIn("Оплати", bugs)
        self.assertEqual(back[0][0][1], "st:home")
        todo, _ = watcher.detail_view("todo", "unoc", self.STATE)
        self.assertIn("TC-9", todo)
        self.assertIn("нема оплати", todo)
        self.assertNotIn("TC-1", todo)
        qs, _ = watcher.detail_view("qs", "unoc", self.STATE)
        self.assertIn("Де кнопка?", qs)
        self.assertNotIn("чуже", qs)

    def test_status_without_reports(self):
        text, rows = watcher.status_view(self.cfg, {"projects": {}, "questions": {}}, self.jobs)
        self.assertIn("Звітів ще немає", text)

    def test_detail_empty_states(self):
        self._report([], [])
        for kind in ("bugs", "todo", "qs"):
            self.assertIn("✅", watcher.detail_view(kind, "unoc", {"questions": {}})[0])

    def test_status_buttons_edit_message_in_place(self):
        self._report([{"id": "BUG-1", "severity": "major", "title": "Щось"}], [])
        tg = self._press("st:bugs:unoc")
        self.assertEqual(tg.edited[0], 9)
        self.assertIn("BUG-1", tg.edited[1])
        self.assertEqual(tg.edited_buttons[0][0][1], "st:home")
        tg = self._press("st:home")
        self.assertIn("Стан", tg.edited[1])
        self.assertEqual(tg.edited_buttons[0][0][1], "st:bugs:unoc")

    def test_status_buttons_reject_unknown_project(self):
        tg = self._press("st:bugs:nope")
        self.assertFalse(hasattr(tg, "edited"))

    def test_menu_has_buttons(self):
        tg = FakeTg([msg(1, "/menu")])
        watcher.handle_telegram(self.cfg, tg, {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        data = [d for row in tg.buttons for _t, d in row]
        self.assertEqual(data, ["menu:test", "menu:status", "menu:projects", "menu:clean", "menu:cancel", "menu:help"])
        self.assertIn("QA-агент", tg.sent[0])

    def test_start_sends_persistent_keyboard_then_menu(self):
        tg = FakeTg([msg(1, "/start")])
        keyboards = []
        orig = tg.send

        def send(text, reply_to=None, buttons=None, keyboard=None):
            keyboards.append(keyboard)
            orig(text, reply_to, buttons, keyboard)
        tg.send = send
        watcher.handle_telegram(self.cfg, tg, {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        self.assertEqual(keyboards[0], watcher.REPLY_KEYBOARD)
        self.assertIsNone(keyboards[1])
        self.assertEqual(len(tg.sent), 2)

    def test_keyboard_buttons_work_as_commands(self):
        for label in watcher.BUTTON_COMMANDS:
            self.assertIn(label, [b for row in watcher.REPLY_KEYBOARD for b in row])
        tg = FakeTg([msg(1, "📊 Стан")])
        watcher.handle_telegram(self.cfg, tg, {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        self.assertIn("Стан QA-агента", tg.sent[0])
        tg = FakeTg([msg(1, "🔎 Перевірити")])
        watcher.handle_telegram(self.cfg, tg, {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        self.assertEqual(self.jobs.take(0), ("unoc", ""))

    def test_keyboard_label_as_answer_to_question_is_still_an_answer(self):
        state = {"tg_offset": 0, "projects": {}, "questions": {"100": {"project": "unoc", "question": "Q?"}}}
        tg = FakeTg([msg(1, "📊 Стан", reply_to=100)])
        watcher.handle_telegram(self.cfg, tg, state, self.jobs)
        self.assertNotIn("100", state["questions"])

    def test_rerun_button_queues_project_without_editing_message(self):
        tg = self._press("rerun:unoc")
        self.assertEqual(self.jobs.take(0), ("unoc", ""))
        self.assertFalse(hasattr(tg, "edited"))
        self._press("rerun:nope")
        self.assertTrue(self.jobs.empty())

    def _press(self, data, cfg=None):
        tg = FakeTg([{"update_id": 1, "callback_query": {"id": "c", "data": data,
                                                          "message": {"chat": {"id": 1}, "message_id": 9}}}])
        watcher.handle_telegram(cfg or self.cfg, tg, {"tg_offset": 0, "projects": {"unoc": {"last_sha": "abcdef123456"}}, "questions": {}}, self.jobs)
        return tg

    def test_menu_test_button_queues_single_project(self):
        self._press("menu:test")
        self.assertEqual(self.jobs.take(0), ("unoc", ""))

    def test_menu_test_button_offers_picker_for_many_projects(self):
        cfg = dict(self.cfg, projects=[{"name": "unoc"}, {"name": "shop"}, {"name": "blog"}])
        tg = self._press("menu:test", cfg)
        self.assertTrue(self.jobs.empty())
        self.assertEqual([d for row in tg.buttons for _t, d in row], ["test:unoc", "test:shop", "test:blog", "menu:home"])
        tg2 = self._press("test:shop", cfg)
        self.assertEqual(self.jobs.take(0), ("shop", ""))

    def test_menu_status_and_cancel_buttons(self):
        tg = self._press("menu:status")
        self.assertIn("abcdef12", tg.sent[0])
        self.assertEqual(tg.buttons[0][0][1], "st:bugs:unoc")
        self.jobs.add("unoc", "x")
        tg = self._press("menu:cancel")
        self.assertTrue(self.jobs.empty())
        self.assertIn("1", tg.sent[0])

    def test_unknown_callback_is_harmless(self):
        tg = self._press("test:nope")
        self.assertTrue(self.jobs.empty())
        self.assertEqual(tg.answered[0], "c")

    def test_cancel_command_clears_queue(self):
        self.jobs.add("unoc", "a")
        tg = FakeTg([msg(1, "/cancel")])
        watcher.handle_telegram(self.cfg, tg, {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        self.assertTrue(self.jobs.empty())
        self.assertIn("1", tg.sent[0])

    def test_short_refusal_is_recorded_without_run(self):
        for i, answer in enumerate(["не потрібно", "Ні.", "не треба, дякую", "ігноруй"]):
            state = {"tg_offset": 0, "projects": {}, "questions": {"100": {"project": "unoc", "question": "Q?"}}}
            tg = FakeTg([msg(1, answer, reply_to=100)])
            watcher.handle_telegram(self.cfg, tg, state, self.jobs)
            self.assertTrue(self.jobs.empty(), answer)
            self.assertIn("Перевірку не запускаю", tg.sent[0])
        text = open(watcher.knowledge_path("unoc"), encoding="utf-8").read()
        self.assertIn("не потрібно", text)  # відповідь у карті є

    def test_informative_answers_still_run(self):
        for answer in ["так", "можна", "ні, створи оплату через Easypay у вкладці Оплати", "нічого не змінилось, перевір"]:
            self.assertFalse(watcher.answer_means_skip(answer), answer)

    def test_answered_question_is_removed(self):
        state = {"tg_offset": 0, "projects": {}, "questions": {"100": {"project": "unoc", "question": "Q?"}}}
        watcher.handle_telegram(self.cfg, FakeTg([msg(1, "так", reply_to=100)]), state, self.jobs)
        self.assertNotIn("100", state["questions"])
        self.assertEqual(watcher.STORE.load()["questions"], {})

    def test_knowledge_append_skips_known_facts(self):
        watcher.knowledge_append("unoc", "Знайдено агентом", ["Факт один", "Факт два"])
        watcher.knowledge_append("unoc", "Знайдено агентом", ["факт один.", "Факт три"])
        text = open(watcher.knowledge_path("unoc"), encoding="utf-8").read()
        self.assertEqual(text.lower().count("факт один"), 1)
        self.assertIn("Факт три", text)
        before = text
        watcher.knowledge_append("unoc", "Знайдено агентом", ["Факт два"])
        self.assertEqual(open(watcher.knowledge_path("unoc"), encoding="utf-8").read(), before)  # без порожнього заголовка

    def test_cleanup_project_prunes_by_config(self):
        reports = os.path.join(watcher.PROJECTS_DIR, "unoc", "reports")
        for i in range(4):
            os.makedirs(os.path.join(reports, "2026-11-1%d_1000_a" % i, "screenshots"))
        watcher.cleanup_project({"keep_reports": 2, "keep_reports_with_bugs": 2}, "unoc")
        self.assertEqual(len(os.listdir(reports)), 2)

    def test_two_answers_merge_into_one_run(self):
        state = {"tg_offset": 0, "projects": {}, "questions": {"1": {"project": "unoc", "question": "A"},
                                                              "2": {"project": "unoc", "question": "B"}}}
        tg = FakeTg([msg(10, "так", reply_to=1), msg(11, "ні", reply_to=2)])
        watcher.handle_telegram(self.cfg, tg, state, self.jobs)
        self.assertEqual(len(self.jobs), 1)

    def test_test_without_name_uses_single_project(self):
        tg = FakeTg([msg(1, "/test")])
        watcher.handle_telegram(self.cfg, tg, {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        self.assertEqual(self.jobs.take(0), ("unoc", ""))

    def test_foreign_chat_is_ignored(self):
        foreign = msg(1, "/test unoc")
        foreign["message"]["chat"]["id"] = 999
        watcher.handle_telegram(self.cfg, FakeTg([foreign]), {"tg_offset": 0, "projects": {}, "questions": {}}, self.jobs)
        self.assertTrue(self.jobs.empty())

    def test_job_is_on_disk_before_offset_is_saved(self):
        state = {"tg_offset": 0, "projects": {}, "questions": {}}
        watcher.handle_telegram(self.cfg, FakeTg([msg(5, "/test unoc")]), state, self.jobs)
        self.assertEqual(store.JobQueue(os.path.join(self.root, "jobs.json")).take(0), ("unoc", ""))
        self.assertEqual(store.load_json(os.path.join(self.root, "state.json"), {})["tg_offset"], 6)


if __name__ == "__main__":
    unittest.main()
