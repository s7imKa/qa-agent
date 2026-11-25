import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import notbugs  # noqa: E402
import store  # noqa: E402
import watcher  # noqa: E402
from test_watcher import FakeTg  # noqa: E402

BUG = {"id": "BUG-001", "title": "Поле «Будинок» збільшується після вводу вулиці", "severity": "minor", "area": "Адреса",
       "expected": "Поле не змінюється", "actual": "З'являється підказка вулиці"}


class RulesTests(unittest.TestCase):
    def test_add_filter_and_prompt(self):
        d = tempfile.mkdtemp()
        notbugs.add(d, BUG)
        notbugs.add(d, BUG, "так задумано для мобільних")  # той самий баг: без дубля, нотатка оновлюється
        rules = notbugs.load(d)
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["note"], "так задумано для мобільних")
        kept, dropped = notbugs.filter_bugs([dict(BUG, id="X", title="  Поле «Будинок» збільшується після вводу ВУЛИЦІ!"),
                                              {"id": "Y", "title": "Інший баг"}], rules)
        self.assertEqual([b["id"] for b in kept], ["Y"])
        self.assertEqual([b["id"] for b in dropped], ["X"])
        block = notbugs.prompt_block(rules)
        self.assertIn("НЕ баги", block)
        self.assertIn("так задумано", block)
        self.assertEqual(notbugs.prompt_block([]), "")

    def test_set_note_appends(self):
        d = tempfile.mkdtemp()
        notbugs.add(d, BUG)
        self.assertTrue(notbugs.set_note(d, BUG["title"], "причина"))
        self.assertFalse(notbugs.set_note(d, "нема такого", "x"))
        self.assertEqual(notbugs.load(d)[0]["note"], "причина")


class ReportMessageTests(unittest.TestCase):
    def test_report_and_file_are_one_message_with_buttons(self):
        calls = []

        class T:
            def send_file(s, path, caption="", buttons=None):
                calls.append(("file", caption, buttons))

            def send(s, text, reply_to=None, buttons=None, keyboard=None):
                calls.append(("msg", text, buttons))
        rep = {"bugs": [BUG, dict(BUG, id="BUG-002", severity="major")], "test_cases": [{"status": "pass"}]}
        watcher.notify_report(T(), {"name": "unoc"}, rep, "/x.html", 3.0, None)
        self.assertEqual(calls[0][0], "file")
        self.assertIn("знайдено багів: 2", calls[0][1])
        self.assertIn("rerun:unoc", [d for row in calls[0][2] for _t, d in row])
        self.assertEqual([c[0] for c in calls].count("file"), 1)
        self.assertEqual(sum(1 for c in calls if c[0] == "msg"), 2)  # лише картки багів

    def test_caption_fits_telegram_limit_with_many_long_bugs(self):
        bugs = [dict(BUG, id="BUG-%03d" % i, title="дуже довга назва " * 20) for i in range(30)]
        cap = watcher.report_caption({"name": "unoc"}, {"bugs": bugs, "test_cases": []}, 90.0)
        self.assertLessEqual(len(cap), 1024)
        self.assertIn("ще", cap)

    def test_caption_without_bugs_is_short(self):
        cap = watcher.report_caption({"name": "unoc"}, {"bugs": [], "test_cases": []}, 5.0)
        self.assertIn("багів не знайдено", cap)
        self.assertLess(len(cap), 120)


class TelegramFlowTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        run = os.path.join(self.root, "projects", "unoc", "reports", "2026-11-20_1000_x")
        os.makedirs(run)
        self.report = os.path.join(run, "report.json")
        json.dump({"bugs": [BUG]}, open(self.report, "w", encoding="utf-8"), ensure_ascii=False)
        self._old = (watcher.STORE, watcher.PROJECTS_DIR)
        watcher.STORE = store.Store(self.root)
        watcher.PROJECTS_DIR = os.path.join(self.root, "projects")
        self.jobs = store.JobQueue(os.path.join(self.root, "jobs.json"))
        self.cfg = {"branch": "dev", "projects": [{"name": "unoc"}]}

    def tearDown(self):
        watcher.STORE, watcher.PROJECTS_DIR = self._old

    def _press(self, data, state):
        tg = FakeTg([{"update_id": 1, "callback_query": {"id": "c", "data": data, "message": {"chat": {"id": 1}, "message_id": 55}}}])
        watcher.handle_telegram(self.cfg, tg, state, self.jobs)
        return tg

    def test_bug_cards_have_buttons_within_telegram_limit(self):
        sent = []

        class T:
            def send(self, text, reply_to=None, buttons=None, keyboard=None):
                sent.append((text, buttons))
        watcher.send_bug_cards(T(), {"name": "unoc"}, {"bugs": [BUG, dict(BUG, id="BUG-002", severity="major")]}, {})
        cards = [b for _t, b in sent if b]
        self.assertEqual(len(cards), 2)
        for rows in cards:
            for _label, data in rows[0]:
                self.assertLessEqual(len(data.encode("utf-8")), 64)
        self.assertIn("BUG-002", sent[0][0])  # важчий баг першим

    def test_by_design_button_teaches_and_reply_adds_reason_without_run(self):
        state = {"tg_offset": 0, "projects": {}, "questions": {}}
        tg = self._press("bug:bd:unoc:BUG-001", state)
        rules = notbugs.load(os.path.join(self.root, "projects", "unoc"))
        self.assertEqual(rules[0]["title"], BUG["title"])
        self.assertEqual(json.load(open(self.report, encoding="utf-8"))["bugs"][0]["user_verdict"], "by_design")
        self.assertEqual(tg.edited[0], 55)
        self.assertEqual(state["questions"]["55"]["kind"], "note")
        # пояснення реплаєм: у правило, перевірку не запускає
        r = FakeTg([{"update_id": 2, "message": {"chat": {"id": 1}, "text": "На мобільних так задумано", "message_id": 60,
                                                  "reply_to_message": {"message_id": 55}}}])
        watcher.handle_telegram(self.cfg, r, state, self.jobs)
        self.assertTrue(self.jobs.empty())
        self.assertIn("мобільних", notbugs.load(os.path.join(self.root, "projects", "unoc"))[0]["note"])
        self.assertNotIn("55", state["questions"])

    def test_note_kind_survives_store_roundtrip(self):
        st = watcher.STORE
        state = {"projects": {"unoc": {}}, "questions": {"9": {"project": "unoc", "question": "Q", "kind": "note"}}}
        st.save_project(state, "unoc")
        self.assertEqual(st.load()["questions"]["9"]["kind"], "note")

    def test_outdated_button_marks_report_without_rule(self):
        tg = self._press("bug:old:unoc:BUG-001", {"tg_offset": 0, "projects": {}, "questions": {}})
        self.assertEqual(notbugs.load(os.path.join(self.root, "projects", "unoc")), [])
        self.assertEqual(json.load(open(self.report, encoding="utf-8"))["bugs"][0]["user_verdict"], "outdated")
        self.assertIn("неактуально", tg.edited[1])

    def test_unknown_project_or_bug_is_rejected(self):
        self._press("bug:bd:nope:BUG-001", {"tg_offset": 0, "projects": {}, "questions": {}})
        self._press("bug:bd:unoc:BUG-999", {"tg_offset": 0, "projects": {}, "questions": {}})
        self.assertEqual(notbugs.load(os.path.join(self.root, "projects", "unoc")), [])


if __name__ == "__main__":
    unittest.main()
