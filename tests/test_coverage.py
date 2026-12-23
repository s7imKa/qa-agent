"""Покриття функціоналу з report.md. Запуск: .venv/bin/python -m unittest discover tests"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import watcher as w  # noqa: E402

REPORT = """# QA-звіт
## Резюме
Текст.
## Покриття функціоналу
Уся інвентаризація.
| Блок | Елемент | Тип | Код | Кейси |
|---|---|---|---|---|
| Реквізити | E-mail | поле | a.js:10 | TC-001, TC-002 |
| Реквізити | Індекс | поле | a.js:20 | TC-003 |
| Сервіси | Меню рядка | кнопка | b.js:5 | не тестується: окремий набір |
| Паспорт | Серія | поле | c.js:7 | |
| СМС | Ліміт 160 | валідація | d.js:1 | заплановано |
## Тест-кейси
| ID | Область | Кейс | Результат | Баг | Пріоритет |
| TC-001 | Реквізити | E-mail | pass | | high |
"""


class Coverage(unittest.TestCase):
    def write(self, text):
        d = tempfile.mkdtemp()
        p = os.path.join(d, "report.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def test_counts_rows(self):
        c = w.coverage(self.write(REPORT))
        self.assertEqual(c["total"], 5)
        self.assertEqual(c["covered"], 2)
        self.assertEqual(c["todo"], ["Паспорт / Серія", "СМС / Ліміт 160"])

    def test_no_section(self):
        self.assertEqual(w.coverage(self.write("# QA\n## Резюме\nx\n")), {"total": 0, "covered": 0, "todo": []})

    def test_missing_file(self):
        self.assertEqual(w.coverage("/nonexistent/report.md")["total"], 0)

    def test_metrics_show_percent(self):
        s = {"bugs": {}, "cases": {"pass": 1}, "coverage": {"total": 5, "covered": 2, "todo": ["x"]}}
        self.assertIn("Покриття функціоналу: <b>40%</b> (2 / 5) ⚠️", w.metrics_lines(s))

    def test_metrics_without_coverage(self):
        self.assertNotIn("Покриття функціоналу", "\n".join(w.metrics_lines({"bugs": {}, "cases": {}})))


if __name__ == "__main__":
    unittest.main()
