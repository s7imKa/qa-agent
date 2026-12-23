"""Структура підсумку прогону в Telegram. Запуск: .venv/bin/python -m unittest discover tests"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import watcher as w  # noqa: E402


def run(cards=None, **kw):
    d = tempfile.mkdtemp()
    report = os.path.join(d, "report.md")
    with open(os.path.join(d, "bugs.json"), "w", encoding="utf-8") as f:
        json.dump(cards or [], f)
    s = {"found": True, "bugs": {}, "cases": {"pass": 0, "fail": 0, "blocked": 0}, "summary": "",
         "minutes": 5, "sha": "d16c9769", "date": "22.12 16:53", "report": report}
    s.update(kw)
    return s


class Plural(unittest.TestCase):
    def test_forms(self):
        f = lambda n: w.plural(n, "проблема", "проблеми", "проблем")  # noqa: E731
        self.assertEqual([f(n) for n in (1, 2, 4, 5, 11, 12, 21, 22, 25, 111)],
                         ["проблема", "проблеми", "проблеми", "проблем", "проблем", "проблем",
                          "проблема", "проблеми", "проблем", "проблем"])


class CaseBar(unittest.TestCase):
    def test_width_and_small_fail_visible(self):
        bar = w.case_bar({"pass": 86, "fail": 3, "blocked": 0})
        self.assertEqual(bar.count("🟩") + bar.count("🟥"), 12)
        self.assertEqual(bar.count("🟥"), 1)
        self.assertNotIn("🟨", bar)

    def test_empty(self):
        self.assertEqual(w.case_bar({}), "")


class ShortSummary(unittest.TestCase):
    def test_cuts_at_sentence(self):
        text = "Перше речення. Друге речення. " + "слово " * 200
        self.assertEqual(w.short_summary(text, 40), "Перше речення. Друге речення.")

    def test_short_kept(self):
        self.assertEqual(w.short_summary("Коротко."), "Коротко.")


class ResultText(unittest.TestCase):
    def test_sections_in_order(self):
        bugs = [{"id": "BUG-002", "severity": "minor", "title": "Друга"},
                {"id": "BUG-001", "severity": "major", "title": "Перша <b>"}]
        s = run(bugs, bugs={"major": 1, "minor": 1}, cases={"pass": 86, "fail": 3, "blocked": 0},
                summary="Усе працює.", history={"new": 2, "repeat": 0, "gone": 5},
                coverage={"total": 60, "covered": 60, "todo": []})
        t = w.result_text("unoc", s)
        order = ["<b>unoc</b> · <code>d16c9769</code> · 22.12 16:53", "🟠 <b>2 нові проблеми</b> (major 1 · minor 1)",
                 "📊 Метрики", "Покриття функціоналу: <b>100%</b> (60 / 60)", "Тест-кейсів: <b>89</b>",
                 "📈 Динаміка проблем", "🆕 Нових: 2 · 🔁 Повторних: 0 · ✔️ Зниклих: 5",
                 "🧪 Технічний підсумок", "Усе працює.", "🐞 Виявлені проблеми",
                 "🟠 <b>BUG-001</b> · Перша &lt;b&gt;", "🟡 <b>BUG-002</b> · Друга",
                 "➡️ Наступна дія", "Виправити 2 баги (major, minor)"]
        pos = [t.find(x) for x in order]
        self.assertNotIn(-1, pos, t)
        self.assertEqual(pos, sorted(pos))

    def test_clean_run(self):
        t = w.result_text("unoc", run(cases={"pass": 5, "fail": 0, "blocked": 0}))
        self.assertIn("🟢 <b>Проблем не знайдено</b>", t)
        self.assertIn("Можна передавати далі", t)
        self.assertNotIn("Виявлені проблеми", t)

    def test_next_action_todo(self):
        s = run(cases={"pass": 1, "fail": 0, "blocked": 2}, coverage={"total": 3, "covered": 2, "todo": ["A / B"]},
                files=4, missing=["a.js"])
        t = w.result_text("unoc", s)
        self.assertIn("Розблокувати 2 кейси", t)
        self.assertIn("Дотестувати 1 елемент функціоналу", t)
        self.assertIn("Покрити 1 змінений файл", t)
        self.assertIn("Покриття змін: 3 / 4 файлів ⚠️", t)

    def test_no_report(self):
        s = run(found=False)
        self.assertIn("Звіт не створено", w.result_text("unoc", s, "збій"))


class RetestText(unittest.TestCase):
    def bug(self, i, status):
        return {"id": "BUG-00%d" % i, "title": "Баг %d" % i, "retest": {"status": status}}

    def test_all_fixed(self):
        t = w.retest_text("unoc", [self.bug(1, "fixed"), self.bug(2, "fixed")], 4)
        self.assertIn("✅ <b>Усе виправлено</b>", t)
        self.assertIn("Можна закривати задачі", t)

    def test_not_fixed(self):
        t = w.retest_text("unoc", [self.bug(1, "fixed"), self.bug(2, "not_fixed"), self.bug(3, "blocked")], 4)
        order = ["🔁 перепровірка", "❌ <b>Ще відтворюється: 1 з 3</b>", "📊 Результат", "🐞 Баги",
                 "❌ <b>BUG-002</b> · Баг 2", "➡️ Наступна дія", "Повернути на доопрацювання 1 баг", "Перевірити вручну 1 баг"]
        pos = [t.find(x) for x in order]
        self.assertNotIn(-1, pos, t)
        self.assertEqual(pos, sorted(pos))


class Section(unittest.TestCase):
    def test_skips_empty(self):
        self.assertEqual(w.section(["a", "b"], [], ["c"]), "a\nb\n\nc")


if __name__ == "__main__":
    unittest.main()
