import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import retention  # noqa: E402


def make_run(reports, name, bugs=0, noise=True):
    d = os.path.join(reports, name)
    os.makedirs(os.path.join(d, "screenshots"))
    with open(os.path.join(d, "report.json"), "w", encoding="utf-8") as f:
        json.dump({"bugs": [{"id": "B%d" % i} for i in range(bugs)]}, f)
    for fn in ("TC-1.png", "page-2026-11-18T10-00-00Z.yml", "console-2026-11-18T10-00-00Z.log"):
        open(os.path.join(d, "screenshots", fn), "w").close()
    return d


class KnowledgeTests(unittest.TestCase):
    def test_duplicates_are_skipped_ignoring_case_marker_and_dot(self):
        existing = "# Карта\n- Угода відкривається з меню Клієнти.\n"
        got = retention.new_lines(existing, ["угода відкривається з меню клієнти", "  - Нова деталь  ", "Нова деталь"])
        self.assertEqual(got, ["Нова деталь"])

    def test_nothing_new_returns_empty(self):
        self.assertEqual(retention.new_lines("- a\n", ["a", "A."]), [])

    def test_short_map_is_kept_whole(self):
        self.assertEqual(retention.knowledge_for_prompt("x" * 100), "x" * 100)

    def test_long_map_keeps_head_and_tail(self):
        text = "START" + "m" * 50000 + "END"
        out = retention.knowledge_for_prompt(text, head=100, tail=200)
        self.assertTrue(out.startswith("START"))  # фундаментальні факти не втрачаються
        self.assertTrue(out.endswith("END"))
        self.assertLess(len(out), 500)


class CleanTests(unittest.TestCase):
    def setUp(self):
        self.reports = os.path.join(tempfile.mkdtemp(), "reports")

    def test_only_bugfree_runs_older_than_keep(self):
        make_run(self.reports, "2026-11-10_1000_a", bugs=2)   # з багами — не чіпаємо
        make_run(self.reports, "2026-11-11_1000_b")           # без багів, старий — видалити
        make_run(self.reports, "2026-11-12_1000_c")           # без багів, старий — видалити
        make_run(self.reports, "2026-11-13_1000_d")           # у трійці найновіших
        make_run(self.reports, "2026-11-14_1000_e")
        make_run(self.reports, "2026-11-15_1000_f")
        self.assertEqual(sorted(retention.bugfree_runs(self.reports, keep_latest=3)),
                         ["2026-11-11_1000_b", "2026-11-12_1000_c"])

    def test_failed_run_without_report_is_never_a_candidate(self):
        os.makedirs(os.path.join(self.reports, "2026-11-01_1000_x"))
        with open(os.path.join(self.reports, "2026-11-01_1000_x", "claude.log"), "w") as f:
            f.write("error")
        make_run(self.reports, "2026-11-02_1000_y")
        self.assertEqual(retention.bugfree_runs(self.reports, keep_latest=0), ["2026-11-02_1000_y"])

    def test_broken_report_json_is_not_a_candidate(self):
        d = make_run(self.reports, "2026-11-01_1000_x")
        open(os.path.join(d, "report.json"), "w").write("{oops")
        self.assertEqual(retention.bugfree_runs(self.reports, keep_latest=0), [])

    def test_dir_size(self):
        d = make_run(self.reports, "2026-11-01_1000_x")
        open(os.path.join(d, "a.bin"), "wb").write(b"x" * 1000)
        self.assertEqual(retention.dir_size(d), 1000 + len(json.dumps({"bugs": []})))


class PruneTests(unittest.TestCase):
    def setUp(self):
        self.reports = os.path.join(tempfile.mkdtemp(), "reports")

    def names(self):
        return sorted(os.listdir(self.reports))

    def test_keeps_newest_n(self):
        for i in range(5):
            make_run(self.reports, "2026-11-1%d_1000_abc" % i)
        removed = retention.prune_reports(self.reports, keep=2, keep_with_bugs=2)
        self.assertEqual(self.names(), ["2026-11-13_1000_abc", "2026-11-14_1000_abc"])
        self.assertEqual(len(removed), 3)

    def test_runs_with_bugs_live_longer(self):
        make_run(self.reports, "2026-11-10_1000_a", bugs=2)  # найстаріший, але з багами
        make_run(self.reports, "2026-11-11_1000_b")
        make_run(self.reports, "2026-11-12_1000_c")
        make_run(self.reports, "2026-11-13_1000_d")
        retention.prune_reports(self.reports, keep=2, keep_with_bugs=10)
        self.assertEqual(self.names(), ["2026-11-10_1000_a", "2026-11-12_1000_c", "2026-11-13_1000_d"])

    def test_bug_runs_are_capped_too(self):
        for i in range(4):
            make_run(self.reports, "2026-11-1%d_1000_x" % i, bugs=1)
        retention.prune_reports(self.reports, keep=1, keep_with_bugs=2)
        self.assertEqual(len(self.names()), 2)

    def test_missing_dir_is_fine(self):
        self.assertEqual(retention.prune_reports(os.path.join(self.reports, "none")), [])

    def test_noise_removed_screenshots_kept(self):
        d = make_run(self.reports, "2026-11-18_1000_a")
        self.assertEqual(retention.prune_run_noise(d), 2)
        self.assertEqual(os.listdir(os.path.join(d, "screenshots")), ["TC-1.png"])
        self.assertTrue(os.path.exists(os.path.join(d, "report.json")))


if __name__ == "__main__":
    unittest.main()
