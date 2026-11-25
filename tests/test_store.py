import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import store  # noqa: E402


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.st = store.Store(self.root)

    def test_roundtrip_splits_by_project(self):
        state = {"tg_offset": 7, "projects": {"a": {"last_sha": "1"}, "b": {"last_sha": "2"}},
                 "questions": {"10": {"project": "a", "question": "qa"}, "11": {"project": "b", "question": "qb"}}}
        for n in ("a", "b"):
            self.st.save_project(state, n)
        self.st.save_offset(state)
        self.assertEqual(store.load_json(self.st.state_path, {}), {"tg_offset": 7})
        self.assertEqual(self.st.load(), state)

    def test_save_project_does_not_touch_other_projects_or_offset(self):
        # імітуємо два процеси: спостерігач і CLI зі застарілим станом
        daemon = {"tg_offset": 50, "projects": {"a": {"last_sha": "new"}, "b": {"last_sha": "bnew"}}, "questions": {}}
        self.st.save_project(daemon, "a")
        self.st.save_project(daemon, "b")
        self.st.save_offset(daemon)
        cli = {"tg_offset": 1, "projects": {"a": {"last_sha": "old"}, "b": {"last_sha": "bold"}}, "questions": {}}
        self.st.save_project(cli, "a")  # CLI тестує лише проєкт a
        loaded = self.st.load()
        self.assertEqual(loaded["projects"]["a"]["last_sha"], "old")
        self.assertEqual(loaded["projects"]["b"]["last_sha"], "bnew")  # чужий проєкт не зачеплено
        self.assertEqual(loaded["tg_offset"], 50)  # offset не відкотився

    def test_reload_project_merges_in_place(self):
        other = {"projects": {"a": {"last_sha": "x"}}, "questions": {"5": {"project": "a", "question": "q"}}}
        self.st.save_project(other, "a")
        mine = {"projects": {"a": {"last_sha": "stale"}}, "questions": {}}
        ps = mine["projects"]["a"]
        self.st.reload_project(mine, "a")
        self.assertIs(mine["projects"]["a"], ps)  # той самий словник, на який можуть тримати посилання
        self.assertEqual(ps["last_sha"], "x")
        self.assertIn("5", mine["questions"])

    def test_questions_are_capped(self):
        qs = {str(i): {"project": "a", "question": "q%d" % i} for i in range(store.MAX_QUESTIONS + 10)}
        state = {"projects": {"a": {}}, "questions": qs}
        self.st.save_project(state, "a")
        loaded = self.st.load()["questions"]
        self.assertEqual(len(loaded), store.MAX_QUESTIONS)
        self.assertIn(str(store.MAX_QUESTIONS + 9), loaded)  # лишаються найновіші
        self.assertNotIn("0", loaded)

    def test_save_json_survives_concurrent_mutation(self):
        path = os.path.join(self.root, "x.json")
        data = {"k": {}}
        stop = threading.Event()

        def mutate():
            i = 0
            while not stop.is_set():
                data["k"][str(i)] = i
                i += 1
                time.sleep(0.001)  # реальний стан змінюється рідко, не в щільному циклі
        t = threading.Thread(target=mutate)
        t.start()
        try:
            for _ in range(50):
                store.save_json(path, data)
        finally:
            stop.set()
            t.join()
        self.assertIsInstance(store.load_json(path, None), dict)


class CorruptStateTests(unittest.TestCase):
    def test_empty_or_broken_state_files_do_not_crash_load(self):
        root = tempfile.mkdtemp()
        st = store.Store(root)
        pd = os.path.join(root, "projects", "a")
        os.makedirs(pd)
        for name, content in (("questions.json", ""), ("state.json", "{oops")):
            open(os.path.join(pd, name), "w").write(content)
        open(os.path.join(root, "state.json"), "w").write("")
        state = st.load()
        self.assertEqual(state["questions"], {})
        self.assertEqual(state["tg_offset"], 0)
        self.assertTrue(any(f.startswith("questions.json.corrupt") for f in os.listdir(pd)))  # зіпсований файл збережено
        self.assertFalse(os.path.exists(os.path.join(pd, "questions.json")))

    def test_corrupt_jobs_file_gives_empty_queue(self):
        path = os.path.join(tempfile.mkdtemp(), "jobs.json")
        open(path, "w").write("")
        self.assertTrue(store.JobQueue(path).empty())


class JobQueueTests(unittest.TestCase):
    def setUp(self):
        self.path = os.path.join(tempfile.mkdtemp(), "jobs.json")

    def test_merge_same_project(self):
        q = store.JobQueue(self.path)
        self.assertFalse(q.add("a", "перше"))
        self.assertFalse(q.add("b", ""))
        self.assertTrue(q.add("a", "друге"))
        self.assertEqual(len(q), 2)
        self.assertEqual(q.take(0), ("a", "перше\n\nдруге"))

    def test_pending_survives_restart(self):
        q = store.JobQueue(self.path)
        q.add("a", "x")
        q2 = store.JobQueue(self.path)
        self.assertEqual(q2.take(0), ("a", "x"))

    def test_running_job_is_not_rerun_after_restart_but_reported(self):
        q = store.JobQueue(self.path)
        q.add("a", "x")
        q.add("b", "y")
        job = q.take(0)  # a почав виконуватись, процес перезапустили без done()
        self.assertEqual(job, ("a", "x"))
        q2 = store.JobQueue(self.path)
        self.assertEqual(q2.interrupted, [("a", "x")])  # про нього скажемо в Telegram
        job_b = q2.take(0)
        self.assertEqual(job_b, ("b", "y"))             # а повторно a не запускаємо
        q2.done(job_b)
        self.assertIsNone(q2.take(0.01))
        self.assertEqual(store.JobQueue(self.path).interrupted, [])  # повідомлення лише один раз

    def test_cancel_pending(self):
        q = store.JobQueue(self.path)
        q.add("a", "x")
        q.add("b", "y")
        running = q.take(0)
        self.assertEqual(q.cancel_pending(), [("b", "y")])
        self.assertTrue(q.empty())
        q.done(running)

    def test_done_removes_job(self):
        q = store.JobQueue(self.path)
        q.add("a", "x")
        job = q.take(0)
        q.done(job)
        self.assertTrue(store.JobQueue(self.path).empty())

    def test_take_timeout_returns_none(self):
        self.assertIsNone(store.JobQueue(self.path).take(0.05))

    def test_take_wakes_on_add(self):
        q = store.JobQueue(self.path)
        threading.Timer(0.05, q.add, args=("a", "")).start()
        self.assertEqual(q.take(2), ("a", ""))


class RunLockTests(unittest.TestCase):
    def test_second_acquire_waits_and_reports(self):
        path = os.path.join(tempfile.mkdtemp(), ".run.lock")
        first = store.RunLock(path)
        first.acquire()
        waited = []
        got = []

        def second():
            lock = store.RunLock(path)
            lock.acquire(on_wait=lambda: waited.append(1))
            got.append(1)
            lock.release()
        t = threading.Thread(target=second)
        t.start()
        t.join(0.3)
        self.assertTrue(t.is_alive())  # чекає, поки перший тримає замок
        self.assertEqual(waited, [1])
        first.release()
        t.join(2)
        self.assertEqual(got, [1])


if __name__ == "__main__":
    unittest.main()


class BackoffTests(unittest.TestCase):
    def test_delay_grows_and_caps(self):
        b = store.Backoff(base=5, cap=60)
        self.assertEqual([b.failure() for _ in range(6)], [5, 10, 20, 40, 60, 60])

    def test_success_resets_and_reports_lost(self):
        b = store.Backoff(base=5, cap=60)
        b.failure()
        b.failure()
        self.assertEqual(b.success(), 2)
        self.assertEqual(b.success(), 0)
        self.assertEqual(b.failure(), 5)

    def test_log_throttled(self):
        b = store.Backoff(base=1, cap=1, log_every=3)
        flags = []
        for _ in range(7):
            b.failure()
            flags.append(b.should_log())
        self.assertEqual(flags, [True, False, False, True, False, False, True])
