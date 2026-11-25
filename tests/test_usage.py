import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import alerts  # noqa: E402
import store  # noqa: E402
import usage  # noqa: E402
import watcher  # noqa: E402

NOW = 1795020000  # довільна фіксована «зараз»


def event(five=0.31, week=0.27, status="allowed", five_status="allowed", reset5=NOW + 3600, reset7=NOW + 86400):
    return json.dumps({"type": "rate_limit_event", "rate_limit_info": {"status": status, "resetsAt": reset5, "rateLimitType": "five_hour", "unifiedWindows": {
        "five_hour": {"utilization": five, "resetsAt": reset5, "status": five_status},
        "seven_day": {"utilization": week, "resetsAt": reset7, "status": "allowed"}}}})


def snap(five=31, week=27, five_status="allowed", reset5=NOW + 3600, reset7=NOW + 86400):
    return {"status": "allowed", "fetched_at": NOW, "windows": {"five_hour": {"pct": five, "resets_at": reset5, "status": five_status},
                                                               "seven_day": {"pct": week, "resets_at": reset7, "status": "allowed"}}}


class ParseTests(unittest.TestCase):
    def test_fraction_becomes_percent(self):
        u = usage.parse_stream("мусор\n" + event(0.31, 0.27), NOW)
        self.assertEqual((u["windows"]["five_hour"]["pct"], u["windows"]["seven_day"]["pct"]), (31, 27))
        self.assertEqual(usage._pct(0.005), 0)
        self.assertEqual(usage._pct(1), 100)
        self.assertEqual(usage._pct(83), 83)  # значення > 1 вважаємо відсотками
        self.assertIsNone(usage._pct("x"))

    def test_last_event_wins_and_garbage_is_ignored(self):
        text = event(0.1) + "\n{not json \"rate_limit_event\"\n" + event(0.5) + "\n"
        self.assertEqual(usage.parse_stream(text)["windows"]["five_hour"]["pct"], 50)
        self.assertIsNone(usage.parse_stream("нічого"))
        self.assertIsNone(usage.parse_stream(None))

    def test_probe_is_cheap_and_isolated(self):
        seen = {}

        def runner(cmd, cwd, **k):
            seen.update(cmd=cmd, cwd=cwd)
            return subprocess.CompletedProcess(cmd, 0, event(), "")
        u = usage.probe("/bin/claude", runner)
        self.assertEqual(u["windows"]["five_hour"]["pct"], 31)
        cmd = seen["cmd"]
        self.assertEqual(cmd[cmd.index("--model") + 1], "haiku")
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")  # без інструментів
        self.assertIn("--no-session-persistence", cmd)
        self.assertEqual(seen["cwd"], tempfile.gettempdir())  # без CLAUDE.md проєкту, щоб не платити за контекст

    def test_probe_failures_give_none(self):
        def boom(cmd, **k):
            raise OSError("нема claude")
        self.assertIsNone(usage.probe("/x", boom))
        self.assertIsNone(usage.probe("/x", lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, "", "err")))

        def slow(cmd, **k):
            raise subprocess.TimeoutExpired(cmd, 1)
        self.assertIsNone(usage.probe("/x", slow))


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), ".usage.json")
        self.calls = 0

    def runner(self, cmd, **k):
        self.calls += 1
        return subprocess.CompletedProcess(cmd, 0, event(), "")

    def test_cache_ttl(self):
        usage.get(self.path, "/c", 180, self.runner, now=NOW)
        usage.get(self.path, "/c", 180, self.runner, now=NOW + 100)
        self.assertEqual(self.calls, 1)  # з кешу
        usage.get(self.path, "/c", 180, self.runner, now=NOW + 200)
        self.assertEqual(self.calls, 2)  # застарів
        usage.get(self.path, "/c", 0, self.runner, now=NOW + 200)
        self.assertEqual(self.calls, 3)  # max_age=0 — завжди свіжий

    def test_no_claude_or_failure_gives_none_and_no_file(self):
        self.assertIsNone(usage.get(self.path, None, 0, self.runner))
        self.assertIsNone(usage.get(self.path, "/c", 0, lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, "", "")))
        self.assertFalse(os.path.exists(self.path))

    def test_corrupt_cache_is_ignored(self):
        open(self.path, "w").write("{oops")
        self.assertIsNotNone(usage.get(self.path, "/c", 180, self.runner, now=NOW))


class FormatTests(unittest.TestCase):
    def test_levels(self):
        self.assertEqual([usage.level(p) for p in (0, 59, 60, 84, 85, 100, None)], ["🟢", "🟢", "🟡", "🟡", "🔴", "🔴", "🟢"])

    def test_line_has_percent_and_reset_time(self):
        text = usage.line(snap(90, 27, reset5=NOW + 1800), NOW)
        self.assertIn("90%", text)
        self.assertIn("🔴", text)
        self.assertIn("за 5 год", text)
        self.assertIn("27% за тиждень", text)
        self.assertIn(time.strftime("%H:%M", time.localtime(NOW + 1800)), text)
        self.assertEqual(usage.line(None), "")
        self.assertEqual(usage.line({"windows": {}}), "")

    def test_reset_on_another_day_shows_date(self):
        self.assertRegex(usage.when(NOW + 3 * 86400, NOW), r"\d\d\.\d\d \d\d:\d\d")
        self.assertEqual(usage.when(None), "?")

    def test_delta_only_within_same_window(self):
        self.assertEqual(usage.delta(snap(31), snap(35)), {"from": 31, "to": 35, "spent": 4})
        self.assertIsNone(usage.delta(snap(95, reset5=NOW + 10), snap(2, reset5=NOW + 99999)))  # вікно скинулось
        self.assertIsNone(usage.delta(None, snap()))


class PauseTests(unittest.TestCase):
    CFG = {"usage_pause_percent": 90, "usage_pause_percent_week": 95}

    def test_below_thresholds_runs(self):
        self.assertIsNone(usage.pause_decision(snap(89, 94), self.CFG))
        self.assertIsNone(usage.pause_decision(None, self.CFG))

    def test_five_hour_threshold(self):
        d = usage.pause_decision(snap(92, reset5=NOW + 500), self.CFG)
        self.assertEqual(d["until"], NOW + 500)
        self.assertIn("92%", d["reason"])

    def test_week_threshold_waits_for_week_reset(self):
        d = usage.pause_decision(snap(10, 96, reset7=NOW + 7777), self.CFG)
        self.assertEqual(d["until"], NOW + 7777)

    def test_rejected_status_blocks_regardless_of_percent(self):
        self.assertEqual(usage.is_blocked(snap(40, five_status="rejected", reset5=NOW + 5)), NOW + 5)
        self.assertEqual(usage.pause_decision(snap(100, reset5=NOW + 5), {})["reason"], "ліміт вичерпано")
        self.assertIsNone(usage.is_blocked(snap(99)))

    def test_threshold_zero_disables_that_check(self):
        self.assertIsNone(usage.pause_decision(snap(99, 99), {"usage_pause_percent": 0, "usage_pause_percent_week": 0}))


# ---------------------------------------------------------------- watcher
class FakeTg:
    on = True
    chat = "1"

    def __init__(self):
        self.sent = []

    def send(self, text, **k):
        self.sent.append(text)


class FakeGl:
    def __init__(self):
        self.pipe_calls = 0
        self.sha = "b" * 40

    def last_success_pipeline(self, path, ref):
        self.pipe_calls += 1
        return {"id": 7, "sha": self.sha}

    def compare(self, path, frm, to):
        return {"commits": [], "diffs": [{"new_path": "src/app.js", "diff": ""}]}

    def commit(self, path, sha):
        return {"id": sha, "title": "t", "author_name": "a"}

    def commit_diff(self, path, sha):
        return [{"new_path": "src/app.js", "diff": ""}]


class GateTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, "projects", "p"))
        self._old = (watcher.STORE, watcher.PROJECTS_DIR, watcher.usage_now, watcher.run_check)
        watcher.STORE = store.Store(self.root)
        watcher.PROJECTS_DIR = os.path.join(self.root, "projects")
        self.project = {"name": "p", "gitlab_path": "g/p", "url": "https://x"}
        self.cfg = {"branch": "dev", "ignore_paths": [], "usage_pause_percent": 90, "usage_pause_percent_week": 95, "projects": [self.project]}
        self.state = {"tg_offset": 0, "projects": {"p": {"last_sha": "a" * 40}}, "questions": {}}
        self.tg, self.gl, self.runs = FakeTg(), FakeGl(), []
        self.usage = snap(10)
        watcher.usage_now = lambda cfg, max_age=180: self.usage
        self.run_result = "/r.html"

        def fake_run(cfg, project, **kw):
            self.runs.append(kw)
            return self.run_result
        watcher.run_check = fake_run

    def tearDown(self):
        watcher.STORE, watcher.PROJECTS_DIR, watcher.usage_now, watcher.run_check = self._old

    def check(self, **kw):
        watcher.check_project(self.cfg, self.gl, self.tg, self.state, self.project, **kw)

    def ps(self):
        return self.state["projects"]["p"]

    def test_normal_run_updates_sha(self):
        self.check()
        self.assertEqual(len(self.runs), 1)
        self.assertEqual(self.ps()["last_sha"], self.gl.sha)

    def test_high_usage_defers_once_and_does_not_poll_gitlab_while_paused(self):
        self.usage = snap(93, reset5=int(time.time()) + 1800)
        self.check()
        self.assertEqual(self.runs, [])
        self.assertEqual(self.ps()["last_sha"], "a" * 40)  # не зараховано як перевірене
        self.assertGreater(self.ps()["paused_until"], time.time())
        self.assertEqual(len(self.tg.sent), 1)
        self.assertIn("відкладено", self.tg.sent[0])
        self.assertIn("93%", self.tg.sent[0])
        calls = self.gl.pipe_calls
        self.check()
        self.check()
        self.assertEqual(len(self.tg.sent), 1)  # без спаму
        self.assertEqual(self.gl.pipe_calls, calls)  # GitLab не опитується
        # persisted: переживає перезапуск
        self.assertIn("paused_until", store.load_json(os.path.join(self.root, "projects", "p", "state.json"), {}))

    def test_resumes_after_reset_with_notice(self):
        self.ps()["paused_until"] = time.time() - 1
        self.usage = snap(5)
        self.check()
        self.assertTrue(any("відновлено" in s for s in self.tg.sent))
        self.assertEqual(len(self.runs), 1)
        self.assertNotIn("paused_until", self.ps())

    def test_manual_run_is_not_deferred_by_soft_threshold_but_blocked_when_exhausted(self):
        self.usage = snap(95)
        self.check(force=True)
        self.assertEqual(len(self.runs), 1)  # користувач попросив явно: працюємо (червоний індикатор уже в повідомленні)
        self.usage = snap(100, five_status="rejected", reset5=int(time.time()) + 600)
        self.check(force=True)
        self.assertEqual(len(self.runs), 1)  # нових запусків нема
        self.assertIn("ліміт Claude вичерпано", self.tg.sent[-1])

    def test_failed_run_retries_once_then_gives_up(self):
        self.run_result = None
        self.check()
        self.assertEqual(self.ps()["last_sha"], "a" * 40)  # не зараховано
        self.assertEqual(self.ps()["fail_count"], 1)
        self.assertEqual(self.tg.sent, [])
        self.check()
        self.assertEqual(self.ps()["last_sha"], self.gl.sha)  # двічі не вдалось: пропускаємо, щоб не крутитись безкінечно
        self.assertEqual(self.ps()["fail_count"], 0)
        self.assertIn("двічі не вдалось", self.tg.sent[-1])

    def test_success_resets_fail_count(self):
        self.ps()["fail_count"] = 1
        self.check()
        self.assertEqual(self.ps()["fail_count"], 0)

    def test_limit_hit_during_run_keeps_commit_pending(self):
        until = time.time() + 900

        def limit_run(cfg, project, **kw):
            self.state["projects"]["p"]["paused_until"] = until
            return None
        watcher.run_check = limit_run
        self.check()
        self.assertEqual(self.ps()["last_sha"], "a" * 40)
        self.assertNotIn("fail_count", self.ps())  # це не «збій», а очікування скиду
        self.assertEqual(self.ps()["paused_until"], until)

    def test_unknown_usage_does_not_block_runs(self):
        self.usage = None
        self.check()
        self.assertEqual(len(self.runs), 1)

    def test_tracking_off_never_probes(self):
        watcher.usage_now = self._old[2]
        self.assertIsNone(watcher.usage_now({"usage_tracking": False}))

    def test_status_shows_usage_uptime_and_pause(self):
        self.usage = snap(83, reset5=int(time.time()) + 1800)
        self.ps()["paused_until"] = time.time() + 600
        old = watcher.HEARTBEAT_PATH
        watcher.HEARTBEAT_PATH = os.path.join(self.root, ".hb.json")
        store.save_json(watcher.HEARTBEAT_PATH, {"ts": time.time(), "started": time.time() - 7500})
        try:
            text, _ = watcher.status_view(self.cfg, self.state, [])
        finally:
            watcher.HEARTBEAT_PATH = old
        self.assertIn("83%", text)
        self.assertIn("працює 2 год", text)
        self.assertIn("призупинено", text)

    def test_notify_shows_spent_limit(self):
        cap = watcher.report_caption({"name": "p"}, {"bugs": [], "test_cases": []}, 2.0, usage.delta(snap(31), snap(36)))
        self.assertIn("~5% ліміту", cap)


class HeartbeatTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), ".hb.json")

    def hb(self):
        return watcher.Heartbeat(tick=20, path=self.path)

    def test_beat_writes_file_and_normal_gap_is_zero(self):
        hb = self.hb()
        self.assertEqual(hb.beat(1000), 0)
        self.assertEqual(hb.beat(1020), 0)
        data = store.load_json(self.path, {})
        self.assertEqual((data["ts"], data["clean"], data["pid"]), (1020, False, os.getpid()))

    def test_sleep_gap_is_detected(self):
        hb = self.hb()
        hb.beat(1000)
        self.assertEqual(hb.beat(1000 + 3600), 3600)  # Mac спав годину
        self.assertEqual(hb.beat(1000 + 3620), 0)  # далі знову норма

    def _run(self, times):
        import threading
        sent = []
        it = iter(times)
        stop = threading.Event()
        hb = self.hb()
        orig_send = watcher.send_with_retry
        watcher.send_with_retry = lambda tg, text, **k: sent.append(text)
        calls = {"n": 0}

        def wait(t):
            calls["n"] += 1
            if calls["n"] >= len(times):
                stop.set()
            return True
        stop.wait = wait
        try:
            hb.run(object(), stop, clock=lambda: next(it))
        finally:
            watcher.send_with_retry = orig_send
        return sent

    def test_real_wake_alerts_once_after_settling(self):
        # сон 30 хв, потім Mac пропрацював 3+ хвилини без провалів
        sent = self._run([1000, 1020, 1020 + 1800] + [1020 + 1800 + 20 * i for i in range(1, 12)])
        self.assertEqual(len(sent), 1)
        self.assertIn("Mac прокинувся", sent[0])
        self.assertIn("30 хв", sent[0])

    def test_short_night_wakeups_do_not_spam(self):
        # кожні 15 хв Mac прокидається на 40 с і знову засинає: жодного повідомлення
        t, times = 1000, []
        for _ in range(8):
            times += [t, t + 20, t + 40]
            t += 900
        self.assertEqual(self._run(times), [])

    def test_night_wakeups_merge_into_one_message_in_the_morning(self):
        t, times = 1000, []
        for _ in range(4):  # нічні мікро-пробудження
            times += [t, t + 20]
            t += 900
        times += [t + 20 * i for i in range(12)]  # ранок: працює безперервно
        sent = self._run(times)
        self.assertEqual(len(sent), 1)
        self.assertIn("коротких пробуджень: 3", sent[0])

    def test_startup_messages(self):
        now = 100000
        self.assertIsNone(watcher.startup_gap_message(None, now))
        self.assertIsNone(watcher.startup_gap_message({"ts": now - 60}, now))  # швидкий перезапуск: тихо
        crash = watcher.startup_gap_message({"ts": now - 3 * 3600, "clean": False}, now)
        self.assertIn("⚠️", crash)
        self.assertIn("3 год", crash)
        self.assertIn("Пропущені пайплайни", crash)
        stopped = watcher.startup_gap_message({"ts": now - 3 * 3600, "clean": True}, now)
        self.assertIn("ℹ️", stopped)  # навмисна зупинка не лякає
        self.assertNotIn("⚠️", stopped)
        self.assertIn("діб", watcher.fmt_duration(3 * 86400))

    def test_clean_flag_written_on_graceful_stop(self):
        hb = self.hb()
        hb.beat(1000, clean=True)
        self.assertTrue(store.load_json(self.path, {})["clean"])


class WatchdogTests(unittest.TestCase):
    def test_alert_after_threshold_then_recovery(self):
        st = {}
        step = lambda alive, now, stopped=False, busy=False: alerts.watchdog_step(st, alive, stopped, busy, now, 120)  # noqa: E731
        self.assertIsNone(step(True, 0))
        self.assertIsNone(step(False, 10))  # щойно впав
        self.assertIsNone(step(False, 100))  # ще не 2 хв
        self.assertEqual(step(False, 131), "alert")
        self.assertIsNone(step(False, 200))  # лише одна тривога
        self.assertEqual(step(True, 300), "recover")
        self.assertIsNone(step(True, 310))

    def test_intentional_stop_and_restart_do_not_alert(self):
        st = {}
        for now in (0, 200, 400):
            self.assertIsNone(alerts.watchdog_step(st, False, True, False, now))  # qa stop
        for now in (0, 200, 400):
            self.assertIsNone(alerts.watchdog_step(st, False, False, True, now))  # перезапуск із меню

    def test_short_outage_never_alerts_and_no_recovery_message(self):
        st = {}
        alerts.watchdog_step(st, False, False, False, 0)
        self.assertIsNone(alerts.watchdog_step(st, True, False, False, 30))  # встиг піднятись

    def test_send_telegram_paths(self):
        d = tempfile.mkdtemp()
        cfgp = os.path.join(d, "config.json")
        self.assertFalse(alerts.send_telegram("x", cfgp))  # нема конфігу
        json.dump({"telegram_bot_token": "ВСТАВ", "telegram_chat_id": "1"}, open(cfgp, "w"))
        self.assertFalse(alerts.send_telegram("x", cfgp))  # заглушка
        json.dump({"telegram_bot_token": "1:abc", "telegram_chat_id": "42"}, open(cfgp, "w"))
        sent = []
        orig = urllib.request.urlopen

        class Resp:
            def __enter__(s):
                return s

            def __exit__(s, *a):
                return False
        urllib.request.urlopen = lambda req, **k: sent.append((req.full_url, json.loads(req.data))) or Resp()
        try:
            self.assertTrue(alerts.send_telegram("тривога", cfgp))
            self.assertIn("/bot1:abc/sendMessage", sent[0][0])
            self.assertEqual((sent[0][1]["chat_id"], sent[0][1]["text"]), ("42", "тривога"))
            urllib.request.urlopen = lambda req, **k: (_ for _ in ()).throw(OSError("нема мережі"))
            self.assertFalse(alerts.send_telegram("x", cfgp))  # мережа впала — без винятку
        finally:
            urllib.request.urlopen = orig


if __name__ == "__main__":
    unittest.main()
