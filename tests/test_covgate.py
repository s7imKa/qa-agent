import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import covgate  # noqa: E402
import render_report  # noqa: E402

FILES = ["app/desktop/src/controller/Viewport.js", "app/desktop/src/view/Viewport.js", "app/desktop/src/view/modules/customer/cSearch.js",
         "app/desktop/src/view/modules/customer/serviceAddressesWindow.js", "app/desktop/src/view/modules/tt/tt.js", "app/desktop/sass/partials/tt-work-info.scss",
         "app/desktop/sass/partials/common.scss", "package-lock.json", "README.md"]
CHANGES = {"diffs": [{"new_path": f} for f in FILES] + [{"old_path": "app/old.js", "deleted_file": True}],
           "commits": [{"sha": "34540b0df1", "title": "feat(cSearch): address matching"}, {"sha": "8bd98d8700", "title": "feat(tt): PID handling"}]}


def case(i, status="pass", **kw):
    c = {"id": "TC-%03d" % i, "title": "Кейс %d" % i, "status": status, "related_change": "", "actual": ""}
    c.update(kw)
    return c


class AreaTests(unittest.TestCase):
    def test_area_keys(self):
        k = covgate.area_key
        self.assertEqual(k("app/desktop/src/view/modules/customer/cSearch.js"), "модуль customer")
        self.assertEqual(k("app/desktop/sass/partials/x.scss"), "стилі (візуальна перевірка)")
        self.assertEqual(k("src/components/CartItem.tsx"), "components CartItem".replace("components", "components"))
        self.assertEqual(k("app/desktop/src/view/Viewport.js"), "view/Viewport")

    def test_required_areas_group_files_and_skip_service_and_deleted(self):
        areas = {a["area"]: a for a in covgate.required_areas(CHANGES)}
        self.assertEqual(set(areas), {"модуль customer", "модуль tt", "стилі (візуальна перевірка)", "view/Viewport", "controller/Viewport"})
        self.assertEqual(areas["модуль customer"]["min_cases"], 4)  # 3 + (2 файли - 1)
        self.assertEqual(areas["стилі (візуальна перевірка)"]["min_cases"], 2)
        flat = {f for a in areas.values() for f in a["files"]}
        self.assertNotIn("package-lock.json", flat)
        self.assertNotIn("README.md", flat)
        self.assertNotIn("app/old.js", flat)
        self.assertEqual(areas["модуль customer"]["commits"], ["34540b0d"])

    def test_min_cases_capped(self):
        ch = {"diffs": [{"new_path": "src/view/modules/big/f%d.js" % i} for i in range(20)]}
        self.assertEqual(covgate.required_areas(ch)[0]["min_cases"], 6)

    def test_block_for_prompt(self):
        text = covgate.coverage_block(covgate.required_areas(CHANGES), 20)
        self.assertIn("Обов'язкове покриття", text)
        self.assertIn("модуль customer**: мінімум 4", text)
        self.assertIn("не менше 20", text)
        self.assertEqual(covgate.coverage_block([], 20), "")


class EvaluateTests(unittest.TestCase):
    areas = covgate.required_areas(CHANGES)

    def test_twelve_cases_with_skips_is_not_ok(self):  # реальний випадок unoc: 12 кейсів, 3 пропущені, області позначені непротестованими
        cases = [case(i, related_change="cSearch.js") for i in range(1, 9)] + [case(10, "skipped", title="Форма TT", actual="немає даних"), case(11, "skipped"), case(12, "skipped")]
        ev = covgate.evaluate({"test_cases": cases, "changes": {"mapped_areas": [{"area": "Форма TT", "files": ["app/desktop/src/view/modules/tt/tt.js"], "tested": False}]}}, self.areas, {})
        self.assertFalse(ev["ok"])
        kinds = [g["kind"] for g in ev["gaps"]]
        self.assertIn("count", kinds)
        self.assertEqual(kinds.count("skipped"), 3)
        tt = [r for r in ev["areas"] if r["area"] == "модуль tt"][0]
        self.assertFalse(tt["covered"])

    def test_well_covered_report_is_ok(self):
        cases, i = [], 0
        for a in self.areas:
            for _ in range(a["min_cases"]):
                i += 1
                cases.append(case(i, related_change=a["files"][0]))
        cases += [case(100 + k) for k in range(30)]
        ev = covgate.evaluate({"test_cases": cases}, self.areas, {"coverage_min_cases": 20})
        self.assertTrue(ev["ok"], ev["gaps"])

    def test_no_areas_no_gaps_for_count(self):
        self.assertTrue(covgate.evaluate({"test_cases": []}, [], {})["ok"])

    def test_agent_flag_untested_overrides_count(self):
        a = [x for x in self.areas if x["area"] == "модуль tt"]
        cases = [case(i, related_change="tt.js") for i in range(1, 6)] + [case(50 + k) for k in range(20)]
        ok = covgate.evaluate({"test_cases": cases}, a, {})
        self.assertTrue(ok["ok"])
        flagged = covgate.evaluate({"test_cases": cases, "changes": {"mapped_areas": [{"area": "tt", "files": a[0]["files"], "tested": False}]}}, a, {})
        self.assertFalse(flagged["ok"])


class MergeTests(unittest.TestCase):
    def base(self):
        return {"test_cases": [case(1), case(2, "skipped", title="Форма TT")], "bugs": [{"id": "BUG-001", "title": "x"}], "questions": [{"id": "Q-1", "question": "Старе?"}],
                "changes": {"mapped_areas": [{"area": "Форма TT", "tested": False}]}, "summary": "Перший прохід", "knowledge_updates": ["a"]}

    def test_ids_and_replacement(self):
        r = self.base()
        ids = covgate.next_ids(r)
        self.assertEqual(ids, {"tc": 3, "bug": 2, "q": 2})
        extra = {"summary": "дотестовано TT", "test_cases": [{"id": "TC-X", "title": "Нове", "status": "pass"}, {"title": "Виконано пропущений", "replaces": "TC-002", "status": "pass", "actual": "ok"},
                                                            {"id": "TC-001", "title": "Колізія ID", "status": "fail"}, {"status": "pass"}],
                 "bugs": [{"id": "BUG-001", "title": "дубль ID"}, {"title": "Новий"}], "questions": [{"question": "старе?"}, {"question": "Нове питання"}],
                 "mapped_areas_update": [{"area": "Форма TT", "tested": True}], "knowledge_updates": ["a", "b"]}
        st = covgate.merge(r, extra, 2)
        self.assertEqual(st, {"cases_added": 2, "cases_updated": 1, "bugs_added": 2})
        by = {c["id"]: c for c in r["test_cases"]}
        self.assertEqual(by["TC-002"]["status"], "pass")  # пропущений кейс оновлено на місці
        self.assertEqual(by["TC-002"]["title"], "Виконано пропущений")  # id лишився, зміст оновлено
        self.assertEqual(len(r["test_cases"]), 4)
        self.assertEqual(len(set(by)), 4)
        self.assertEqual([b["id"] for b in r["bugs"]], ["BUG-001", "BUG-002", "BUG-003"])
        self.assertEqual([q["question"] for q in r["questions"]], ["Старе?", "Нове питання"])  # дубль питання не додається
        self.assertTrue(r["changes"]["mapped_areas"][0]["tested"])
        self.assertEqual(r["knowledge_updates"], ["a", "b"])
        self.assertIn("Дотестування (прохід 2): дотестовано TT", r["summary"])

    def test_garbage_extra_is_harmless(self):
        r = self.base()
        before = json.dumps(r, sort_keys=True)
        covgate.merge(r, {"test_cases": ["x", None, {}], "bugs": [1], "questions": [{}], "mapped_areas_update": [None]}, 2)
        self.assertEqual(json.dumps(r, sort_keys=True), before)


class WiringTests(unittest.TestCase):
    def test_prompts_and_watcher(self):
        root = os.path.join(os.path.dirname(__file__), "..")
        self.assertIn("{coverage_block}", open(os.path.join(root, "prompts", "auto-run.md"), encoding="utf-8").read())
        follow = open(os.path.join(root, "prompts", "followup.md"), encoding="utf-8").read()
        for key in ("{gaps}", "{existing_cases}", "{out_path}", "{next_tc}", "{next_bug}", "{pass_no}"):
            self.assertIn(key, follow)
        out = follow.format(branch="dev", pass_no=2, project="p", url="u", run_dir="r", login_block="", focus="", not_bugs_block="", gaps="g", existing_cases="e", context_blocks="",
                            knowledge="k", next_tc="013", next_bug="002", out_path="o")  # шаблон форматується без KeyError
        self.assertIn("TC-013", out)
        src = open(os.path.join(root, "tools", "watcher.py"), encoding="utf-8").read()
        for part in ("run_coverage_gate(", "covgate.required_areas(changes", "covgate.merge(", "cost.gate(cfg)"):
            self.assertIn(part, src)
        self.assertIn("Обов'язкове покриття змін", open(os.path.join(root, ".claude", "agents", "qa-tester.md"), encoding="utf-8").read())

    def test_report_renders_coverage_card(self):
        r = {"title": "t", "bugs": [], "test_cases": [], "coverage": {"required": [{"area": "модуль tt", "files": ["a/tt.js"], "need": 3, "have": 1, "covered": False}], "executed": 12, "min_total": 20,
                                                                   "ok": False, "passes": [{"cases_added": 5, "cases_updated": 1}], "gaps": ["область «модуль tt»: виконано 1 з 3"]}}
        html = render_report.render_html(r, "/tmp")
        for part in ("Покриття змін (Coverage Gate)", "прогалина", "модуль tt", "додано кейсів: 6"):
            self.assertIn(part, html)


if __name__ == "__main__":
    unittest.main()
