import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import store  # noqa: E402,F401
import verify  # noqa: E402
import watcher  # noqa: E402

BUG = {"id": "BUG-1", "title": "Кнопка не працює", "severity": "major", "url": "https://x/y", "steps": ["Відкрити /y", "Натиснути «Ок»"],
       "preconditions": "залогінений", "expected": "e", "actual": "a",
       "how_found": "СЕКРЕТНЕ-МІРКУВАННЯ", "suggestion": "ПІДКАЗКА", "console": ["err"], "evidence": ["screenshots/b.png"],
       "related_change": "file.js"}


class BriefTests(unittest.TestCase):
    def test_verifier_does_not_see_authors_reasoning(self):
        brief = verify.bug_brief(BUG)
        self.assertEqual(sorted(brief), ["actual", "expected", "id", "preconditions", "steps", "title", "url"])
        prompt = verify.build_prompt("{bug_json} {result_path} {shots_dir} {bug_id} {project} {url} {login_block}",
                                     {"name": "p", "url": "https://x"}, "", BUG, "/r.json", "/s")
        for leaked in ("СЕКРЕТНЕ", "ПІДКАЗКА", "file.js", "screenshots/b.png"):
            self.assertNotIn(leaked, prompt)
        self.assertIn("Натиснути «Ок»", prompt)

    def test_real_prompt_template_formats(self):
        with open(watcher.VERIFY_PROMPT_PATH, encoding="utf-8") as f:
            text = verify.build_prompt(f.read(), {"name": "p", "url": "https://x"}, "логін", BUG, "/r/result.json", "/r/shots")
        self.assertIn("/r/result.json", text)
        self.assertIn('"result": "reproduced | partial', text)


class ParseTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def write(self, data):
        p = os.path.join(self.d, "verify", "BUG-1", "result.json")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(data if isinstance(data, str) else json.dumps(data))
        return p

    def test_valid_and_relative_evidence(self):
        p = self.write({"result": "reproduced", "observed": "так", "evidence": [os.path.join(self.d, "verify", "BUG-1", "s.png")]})
        res = verify.parse_result(p, self.d)
        self.assertEqual(res["result"], "reproduced")
        self.assertEqual(res["evidence"], [os.path.join("verify", "BUG-1", "s.png")])

    def test_bad_inputs_become_error_not_doubtful(self):
        self.assertEqual(verify.parse_result(os.path.join(self.d, "none.json"))["result"], "error")
        self.assertEqual(verify.parse_result(self.write("{oops"))["result"], "error")
        self.assertEqual(verify.parse_result(self.write({"result": "maybe"}))["result"], "error")
        self.assertEqual(verify.parse_result(self.write([1, 2]))["result"], "error")


class ApplyTests(unittest.TestCase):
    def test_not_reproduced_moves_to_doubtful_others_stay(self):
        rep = {"bugs": [{"id": "A"}, {"id": "B"}, {"id": "C"}, {"id": "D"}, {"id": "E"}]}
        counts = verify.apply_results(rep, {
            "A": {"result": "reproduced"}, "B": {"result": "not_reproduced"}, "C": {"result": "partial"},
            "D": {"result": "error"}})  # E не перевірявся (понад ліміт)
        self.assertEqual([b["id"] for b in rep["bugs"]], ["A", "C", "D", "E"])
        self.assertEqual([b["id"] for b in rep["doubtful_bugs"]], ["B"])
        self.assertEqual(rep["bugs"][0]["verification"]["result"], "reproduced")
        self.assertNotIn("verification", rep["bugs"][3])
        self.assertEqual((counts["reproduced"], counts["not_reproduced"], counts["partial"], counts["error"]), (1, 1, 1, 1))
        self.assertIn("не відтворилось: 1", verify.summary(counts))


class VerifyFlowTests(unittest.TestCase):
    """verify_bugs з підробленим runner: без Claude і без браузера."""

    def setUp(self):
        self.run_dir = tempfile.mkdtemp()
        self._find = watcher.find_bin
        watcher.find_bin = lambda name, extra=(): "/bin/" + name
        self.cfg = {"playwright_mcp_version": "0.0.85", "browser": "chrome", "restrict_agent_access": True, "claude_model": "",
                    "claude_path": "/bin/claude", "verify_timeout_min": 1, "verify_max_bugs": 2}
        self.project = {"name": "p", "url": "https://x", "login": {"username": "u", "password": "SECRET-PW"}}

    def tearDown(self):
        watcher.find_bin = self._find

    def test_each_bug_gets_fresh_isolated_run_and_results_are_merged(self):
        seen = []

        def runner(cmd, prompt, cwd, timeout, log_path):
            seen.append((cmd, prompt, cwd))
            result_path = os.path.join(cwd, "result.json")
            data = {"result": "not_reproduced" if "BUG-2" in prompt.split("```")[1] else "reproduced", "observed": "o"}
            json.dump(data, open(result_path, "w"))
            return 0

        report = {"bugs": [dict(BUG, id="BUG-1"), dict(BUG, id="BUG-2", severity="minor"), dict(BUG, id="BUG-3", severity="trivial")]}
        counts, results = watcher.verify_bugs(self.cfg, self.project, self.run_dir, report, tg=None, runner=runner)
        self.assertEqual(len(seen), 2)  # verify_max_bugs = 2 → третій не перевірявся
        cwds = {c for _cmd, _p, c in seen}
        self.assertEqual(len(cwds), 2)  # окрема папка (і окремий браузер) на кожен баг
        for cmd, prompt, cwd in seen:
            self.assertIn("SECRET-PW", prompt)  # логін потрібен, щоб увійти
            self.assertNotIn("СЕКРЕТНЕ", prompt)
            allow = cmd[cmd.index("--allowedTools") + 1].split(",")
            self.assertTrue(all(cwd in a for a in allow if a.startswith(("Edit(", "Read("))))  # лише своя папка
            mcp = json.load(open(os.path.join(cwd, ".mcp-run.json")))
            self.assertIn("--isolated", mcp["mcpServers"]["playwright"]["args"])
        self.assertEqual([b["id"] for b in report["bugs"]], ["BUG-1", "BUG-3"])
        self.assertEqual([b["id"] for b in report["doubtful_bugs"]], ["BUG-2"])
        self.assertEqual(counts["reproduced"], 1)

    def test_runner_failure_keeps_bug(self):
        report = {"bugs": [dict(BUG)]}
        counts, _ = watcher.verify_bugs(self.cfg, self.project, self.run_dir, report, runner=lambda *a, **k: "timeout")
        self.assertEqual(len(report["bugs"]), 1)  # збій перевірки не робить баг сумнівним
        self.assertEqual(report["bugs"][0]["verification"]["result"], "error")
        self.assertIn("не вклалась", report["bugs"][0]["verification"]["notes"])

    def test_no_bugs_means_no_runs(self):
        self.assertIsNone(watcher.verify_bugs(self.cfg, self.project, self.run_dir, {"bugs": []}, runner=lambda *a, **k: 1 / 0))


if __name__ == "__main__":
    unittest.main()
