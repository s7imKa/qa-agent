import json
import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import store  # noqa: E402
import watcher  # noqa: E402


class FakeTg:
    on = True
    chat = "1"

    def __init__(self, updates=()):
        self._updates = list(updates)
        self.sent, self.edited, self.answered = [], [], []
        self.buttons = None

    def updates(self, offset, wait=0):
        return [u for u in self._updates if u["update_id"] >= offset]

    def send(self, text, reply_to=None, buttons=None):
        self.sent.append(text)
        self.buttons = buttons

    def edit(self, message_id, text, buttons=None):
        self.edited.append((message_id, text, buttons))

    def answer_callback(self, cid, text=""):
        self.answered.append(text)


_uid = [0]


def press(data):
    _uid[0] += 1  # у кожного натискання свій update_id, як у справжнього Telegram
    return {"update_id": _uid[0] + 100, "callback_query": {"id": "c", "data": data, "message": {"chat": {"id": 1}, "message_id": 9}}}


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.config_path = os.path.join(self.root, "config.json")
        self.raw = {"gitlab_token": "SECRET-TOKEN", "branch": "dev", "projects": [
            {"name": "unoc", "gitlab_path": "g/unoc", "url": "https://u", "jira": {"api_token": "J1"}, "enabled": True},
            {"name": "shop", "gitlab_path": "g/shop", "url": "https://s", "enabled": True}]}
        with open(self.config_path, "w", encoding="utf-8") as f:
            json.dump(self.raw, f, ensure_ascii=False)
        os.chmod(self.config_path, 0o600)
        self.projects = os.path.join(self.root, "projects")
        for name in ("unoc", "shop"):
            d = os.path.join(self.projects, name)
            os.makedirs(os.path.join(d, "code", "src"))
            os.makedirs(os.path.join(d, "reports", "2026-11-18_1000_a"))
            os.makedirs(os.path.join(d, "tests", "specs"))
            open(os.path.join(d, "knowledge.md"), "w").write("# карта")
            open(os.path.join(d, "code", "src", "a.js"), "w").write("x" * 2000)
            open(os.path.join(d, "tests", "specs", "a.spec.ts"), "w").write("t")
        self._old = (watcher.CONFIG_PATH, watcher.PROJECTS_DIR, watcher.STORE, watcher.RUNNING_PATH, watcher.usage_now)
        watcher.CONFIG_PATH, watcher.PROJECTS_DIR = self.config_path, self.projects
        watcher.STORE = store.Store(self.root)
        watcher.RUNNING_PATH = os.path.join(self.root, ".running.json")
        watcher.usage_now = lambda cfg, max_age=180: None
        watcher.BUSY.clear()
        self.cfg = json.loads(json.dumps(self.raw))
        self.state = {"tg_offset": 0, "projects": {"unoc": {"last_sha": "a"}, "shop": {"last_sha": "b"}},
                      "questions": {"1": {"project": "unoc", "question": "q"}, "2": {"project": "shop", "question": "q2"}}}
        self.jobs = store.JobQueue(os.path.join(self.root, "jobs.json"))

    def tearDown(self):
        (watcher.CONFIG_PATH, watcher.PROJECTS_DIR, watcher.STORE, watcher.RUNNING_PATH, watcher.usage_now) = self._old
        watcher.BUSY.clear()

    def saved(self):
        return json.load(open(self.config_path, encoding="utf-8"))

    # ---- видалення
    def test_remove_deletes_everything_but_only_that_project(self):
        self.jobs.add("unoc", "x")
        self.jobs.add("shop", "y")
        ok, _ = watcher.remove_project(self.cfg, self.state, self.jobs, "unoc")
        self.assertTrue(ok)
        self.assertEqual([p["name"] for p in self.saved()["projects"]], ["shop"])  # з config.json
        self.assertEqual([p["name"] for p in self.cfg["projects"]], ["shop"])  # з пам'яті працюючого watcher
        self.assertFalse(os.path.exists(os.path.join(self.projects, "unoc")))  # папка з кодом, звітами, тестами, картою
        self.assertTrue(os.path.exists(os.path.join(self.projects, "shop", "code", "src", "a.js")))  # чужий проєкт цілий
        self.assertEqual(self.jobs.take(0), ("shop", "y"))  # завдання unoc скасовано
        self.assertNotIn("unoc", self.state["projects"])
        self.assertEqual(list(self.state["questions"]), ["2"])

    def test_config_keeps_everything_else_perms_and_backup(self):
        watcher.remove_project(self.cfg, self.state, self.jobs, "shop")
        raw = self.saved()
        self.assertEqual((raw["gitlab_token"], raw["branch"]), ("SECRET-TOKEN", "dev"))
        self.assertEqual(raw["projects"][0]["jira"], {"api_token": "J1"})  # Jira іншого проєкту не зачеплена
        self.assertEqual(stat.S_IMODE(os.stat(self.config_path).st_mode), 0o600)  # секрети не стали читабельними всім
        bak = self.config_path + ".bak"
        self.assertEqual(stat.S_IMODE(os.stat(bak).st_mode), 0o600)
        self.assertEqual([p["name"] for p in json.load(open(bak))["projects"]], ["unoc", "shop"])  # копія для відкату

    def test_refuses_while_check_is_running(self):
        watcher.BUSY.set()
        ok, msg = watcher.remove_project(self.cfg, self.state, self.jobs, "unoc")
        self.assertFalse(ok)
        self.assertIn("іде перевірка", msg)
        self.assertEqual(len(self.saved()["projects"]), 2)
        self.assertTrue(os.path.exists(os.path.join(self.projects, "unoc")))
        watcher.BUSY.clear()
        json.dump({"project": "unoc"}, open(watcher.RUNNING_PATH, "w"))  # прогін іде в іншому процесі (qa test)
        self.assertFalse(watcher.remove_project(self.cfg, self.state, self.jobs, "unoc")[0])

    def test_unknown_and_dangerous_names_are_rejected(self):
        self.assertFalse(watcher.remove_project(self.cfg, self.state, self.jobs, "nope")[0])
        for bad in ("../x", ".hidden", "a/b", "", "."):
            with self.assertRaises(ValueError):
                watcher._safe_project_dir(bad)
        evil = dict(self.cfg, projects=self.cfg["projects"] + [{"name": "../outside"}])
        outside = os.path.join(self.root, "outside")
        os.makedirs(outside)
        with self.assertRaises(ValueError):  # навіть якщо запис у конфігу такий — поза projects/ не видаляємо
            watcher.remove_project(evil, self.state, self.jobs, "../outside")
        self.assertTrue(os.path.isdir(outside))

    def test_symlink_inside_project_does_not_delete_target(self):
        target = os.path.join(self.root, "precious")
        os.makedirs(target)
        open(os.path.join(target, "keep.txt"), "w").write("x")
        os.symlink(target, os.path.join(self.projects, "unoc", "link"))
        watcher.remove_project(self.cfg, self.state, self.jobs, "unoc")
        self.assertTrue(os.path.exists(os.path.join(target, "keep.txt")))  # rmtree не йде за посиланням

    def test_corrupt_config_aborts_before_deleting_anything(self):
        open(self.config_path, "w").write("{oops")
        with self.assertRaises(ValueError):
            watcher.remove_project(self.cfg, self.state, self.jobs, "unoc")
        self.assertTrue(os.path.exists(os.path.join(self.projects, "unoc")))  # спершу конфіг, потім диск: нічого не втрачено

    def test_pause_and_resume_keep_data(self):
        watcher.set_project_enabled(self.cfg, "unoc", False)
        self.assertFalse(self.saved()["projects"][0]["enabled"])
        self.assertFalse(self.cfg["projects"][0]["enabled"])
        self.assertTrue(os.path.exists(os.path.join(self.projects, "unoc", "knowledge.md")))
        watcher.set_project_enabled(self.cfg, "unoc", True)
        self.assertTrue(self.saved()["projects"][0]["enabled"])

    def test_footprint(self):
        f = watcher.project_footprint("unoc")
        self.assertEqual((f["reports"], f["specs"]), (1, 1))
        self.assertGreaterEqual(f["sizes"]["code"], 2000)
        self.assertTrue(f["knowledge"])
        self.assertEqual(watcher.project_footprint("nope")["total"], 0)

    # ---- Telegram
    def run_tg(self, tg):
        watcher.handle_telegram(self.cfg, tg, self.state, self.jobs)

    def test_projects_command_lists_with_buttons(self):
        tg = FakeTg([{"update_id": 1, "message": {"chat": {"id": 1}, "text": "/projects", "message_id": 1}}])
        self.run_tg(tg)
        self.assertIn("unoc", tg.sent[0])
        self.assertEqual([d for row in tg.buttons for _t, d in row], ["pj:toggle:unoc", "pj:rm:unoc", "pj:toggle:shop", "pj:rm:shop"])

    def test_two_step_confirmation_before_delete(self):
        tg = FakeTg([press("pj:rm:unoc")])
        self.run_tg(tg)
        text, rows = tg.edited[0][1], tg.edited[0][2]
        for part in ("Видалити проєкт unoc", "назавжди", "config.json.bak", "код проєкту", "автотести", "Репозиторій у GitLab"):
            self.assertIn(part, text)
        self.assertNotIn("pj:rmyes:unoc", [d for row in rows for _t, d in row])  # ще не остаточне підтвердження
        self.assertTrue(os.path.exists(os.path.join(self.projects, "unoc")))
        tg = FakeTg([press("pj:rm2:unoc")])
        self.run_tg(tg)
        self.assertIn("Остаточне підтвердження", tg.edited[0][1])
        self.assertIn("pj:rmyes:unoc", [d for row in tg.edited[0][2] for _t, d in row])
        self.assertTrue(os.path.exists(os.path.join(self.projects, "unoc")))  # навіть тепер нічого не видалено

    def test_confirm_button_deletes_and_reports(self):
        tg = FakeTg([press("pj:rmyes:unoc")])
        self.run_tg(tg)
        self.assertFalse(os.path.exists(os.path.join(self.projects, "unoc")))
        self.assertIn("видалено", tg.edited[0][1])
        self.assertNotIn("unoc", [p["name"] for p in self.saved()["projects"]])

    def test_cancel_and_toggle_buttons(self):
        tg = FakeTg([press("pj:home")])
        self.run_tg(tg)
        self.assertIn("Проєкти", tg.edited[0][1])
        self.assertTrue(os.path.exists(os.path.join(self.projects, "unoc")))
        tg = FakeTg([press("pj:toggle:shop")])
        self.run_tg(tg)
        self.assertFalse(self.saved()["projects"][1]["enabled"])
        self.assertIn("призупинено", tg.edited[0][1])

    def test_remove_command_with_name_goes_straight_to_confirmation(self):
        tg = FakeTg([{"update_id": 1, "message": {"chat": {"id": 1}, "text": "/remove shop", "message_id": 1}}])
        self.run_tg(tg)
        self.assertIn("Видалити проєкт shop", tg.sent[0])
        self.assertTrue(os.path.exists(os.path.join(self.projects, "shop")))

    def test_foreign_chat_cannot_delete(self):
        evil = press("pj:rmyes:unoc")
        evil["callback_query"]["message"]["chat"]["id"] = 999
        self.run_tg(FakeTg([evil]))
        self.assertTrue(os.path.exists(os.path.join(self.projects, "unoc")))

    def test_unknown_project_in_button_is_ignored(self):
        self.run_tg(FakeTg([press("pj:rmyes:ghost")]))
        self.assertEqual(len(self.saved()["projects"]), 2)

    def test_removing_while_busy_is_explained(self):
        watcher.BUSY.set()
        tg = FakeTg([press("pj:rmyes:unoc")])
        self.run_tg(tg)
        self.assertIn("іде перевірка", tg.edited[0][1])
        self.assertTrue(os.path.exists(os.path.join(self.projects, "unoc")))


if __name__ == "__main__":
    unittest.main()
