import io
import os
import sys
import tarfile
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import code_access  # noqa: E402
import render_report  # noqa: E402
import watcher  # noqa: E402


def make_tar(path, files, extra=None):
    with tarfile.open(path, "w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo("proj-abc/" + name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        for info in extra or []:
            tar.addfile(info)


class ExtractTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.tar = os.path.join(self.d, "a.tar.gz")
        self.dest = os.path.join(self.d, "code")

    def files(self):
        out = set()
        for base, _dirs, fs in os.walk(self.dest):
            for f in fs:
                out.add(os.path.relpath(os.path.join(base, f), self.dest))
        return out

    def test_keeps_source_drops_secrets_and_ballast(self):
        make_tar(self.tar, {
            "src/app.js": b"x", "src/routes/phone.js": b"y", "README.md": b"r",
            ".env": b"SECRET=1", ".env.production": b"S=2", "keys/server.pem": b"k", "deploy/id_rsa": b"k",
            "node_modules/lib/i.js": b"n", "dist/bundle.js": b"b", "img/logo.png": b"p", "yarn.lock": b"l",
            "src/big.js": b"z" * 2048, "static/app.min.js": b"m",
        })
        st = code_access.safe_extract(self.tar, self.dest, max_file_bytes=1024)
        self.assertEqual(self.files(), {"src/app.js", "src/routes/phone.js", "README.md"})
        self.assertEqual((st["secret"], st["big"]), (4, 1))

    def test_unsafe_members_are_ignored(self):
        link = tarfile.TarInfo("proj-abc/link")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        make_tar(self.tar, {"../evil.js": b"e", "ok.js": b"o"}, extra=[link])
        code_access.safe_extract(self.tar, self.dest)
        self.assertEqual(self.files(), {"ok.js"})
        self.assertFalse(os.path.exists(os.path.join(self.d, "evil.js")))

    def test_total_size_cap(self):
        make_tar(self.tar, {"a.js": b"x" * 600, "b.js": b"y" * 600})
        code_access.safe_extract(self.tar, self.dest, max_total_bytes=1000)
        self.assertEqual(len(self.files()), 1)


class PrepareTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.code = os.path.join(self.d, "code")
        self.calls = 0

    def download(self, dest):
        self.calls += 1
        make_tar(dest, {"src/a.js": b"v%d" % self.calls})

    def test_same_sha_is_cached_new_sha_replaces(self):
        code_access.prepare(self.code, "sha1", self.download)
        _, stats = code_access.prepare(self.code, "sha1", self.download)
        self.assertIsNone(stats)
        self.assertEqual(self.calls, 1)  # вдруге не качали
        code_access.prepare(self.code, "sha2", self.download)
        self.assertEqual(self.calls, 2)
        self.assertEqual(open(os.path.join(self.code, "src", "a.js")).read(), "v2")
        self.assertEqual(open(os.path.join(self.code, code_access.MARKER)).read(), "sha2")

    def test_failed_download_keeps_old_code_and_cleans_temp(self):
        code_access.prepare(self.code, "sha1", self.download)

        def boom(dest):
            raise OSError("мережа")
        with self.assertRaises(OSError):
            code_access.prepare(self.code, "sha2", boom)
        self.assertEqual(open(os.path.join(self.code, code_access.MARKER)).read(), "sha1")
        self.assertEqual(sorted(os.listdir(self.d)), ["code"])  # без .tmp і .tar.gz


class IntegrationTests(unittest.TestCase):
    def test_prepare_code_failure_falls_back_to_diff(self):
        class GL:
            def download_archive(self, *a):
                raise OSError("нема доступу")
        cfg = {"code_access": True, "code_max_mb": 1, "code_max_file_kb": 1}
        proj = {"name": "p", "gitlab_path": "g/p"}
        self.assertIsNone(watcher.prepare_code(cfg, GL(), proj, "abc", tempfile.mkdtemp()))
        self.assertIn("недоступний", watcher.code_block(None, None))

    def test_disabled_or_no_gitlab_means_no_code(self):
        proj = {"name": "p", "gitlab_path": "g/p"}
        self.assertIsNone(watcher.prepare_code({"code_access": False}, object(), proj, "abc", "/tmp"))
        self.assertIsNone(watcher.prepare_code({"code_access": True}, None, proj, "abc", "/tmp"))

    def test_code_block_and_prompt_template(self):
        d = tempfile.mkdtemp()
        os.makedirs(os.path.join(d, "src"))
        open(os.path.join(d, "app.js"), "w").close()
        block = watcher.code_block(d, "abcdef123456")
        self.assertIn("abcdef12", block)
        self.assertIn("src/", block)
        with open(watcher.PROMPT_PATH, encoding="utf-8") as f:  # шаблон форматується без KeyError
            out = f.read().format(branch="dev", project="p", url="u", run_dir="r", code_block=block, tasks_block="", not_bugs_block="", regression_block="", explorer_block="", planner_block="", assertions_block="", coverage_block="", login_block="",
                                  focus="f", smoke_pages="s", knowledge="k", from_sha="a", to_sha="b")
        self.assertIn("Код проєкту", out)

    def test_claude_command_denies_secrets_inside_code(self):
        code = "/x/projects/p/code"
        cmd = watcher.claude_command("claude", {"restrict_agent_access": True, "claude_model": ""}, "/m", "/r", "/x/projects/p", code_dir=code)
        deny = cmd[cmd.index("--disallowedTools") + 1].split(",")
        self.assertIn("Read(//x/projects/p/code/**/.env*)", deny)
        allow = cmd[cmd.index("--allowedTools") + 1].split(",")
        self.assertIn("Read(//x/projects/p/**)", allow)  # код лежить у папці проєкту — читається
        self.assertFalse(any(a.startswith("Edit(") and "/code" in a for a in allow))  # але не пишеться

    def test_code_refs_are_rendered(self):
        html = render_report.render_html({"bugs": [{"id": "B1", "severity": "minor", "title": "t", "steps": [], "code_refs": ["a/b.js:5"]}],
                                          "test_cases": [{"id": "T1", "title": "t", "status": "pass", "code_refs": ["c/d.js:9"]}]}, tempfile.mkdtemp())
        self.assertIn("a/b.js:5", html)
        self.assertIn("c/d.js:9", html)


if __name__ == "__main__":
    unittest.main()
