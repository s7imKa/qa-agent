"""Release base lookup. Run: .venv/bin/python -m unittest discover tests"""
import os
import sys
import unittest
import urllib.error

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import watcher as w  # noqa: E402


class FakeGitLab(w.GitLab):
    def __init__(self, branches, release_branch=None):
        self.base, self.h, self.release_branch = "https://gl/api/v4", {}, release_branch
        self.branches = branches

    def get(self, path, **params):
        name = path.rsplit("/", 1)[-1]
        if name not in self.branches:
            raise urllib.error.HTTPError(path, 404, "not found", {}, None)
        return {"name": name}


class ReleaseBaseTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.orig = w.http

        def fake_http(method, url, headers, *a, **k):
            self.calls.append(url)
            dates = {"master": "2026-12-01", "stage": "2026-12-10", "main": "2026-11-01"}
            branch = next(b for b in dates if "refs%%5B%%5D=%s&" % b in url)
            return {"id": "base-" + branch, "committed_date": dates[branch]}
        w.http = fake_http

    def tearDown(self):
        w.http = self.orig

    def test_freshest_merge_wins(self):
        gl = FakeGitLab({"main", "master", "stage"})
        self.assertEqual(gl.release_base({"gitlab_path": "g/p"}, "head1"), ("stage", "base-stage"))
        self.assertIn("refs%5B%5D=head1", self.calls[0])

    def test_only_existing_branches(self):
        gl = FakeGitLab({"main"})
        self.assertEqual(gl.release_base({"gitlab_path": "g/p"}, "h"), ("main", "base-main"))

    def test_project_setting_wins(self):
        gl = FakeGitLab({"main", "stage"}, release_branch="main")
        self.assertEqual(gl.release_base({"gitlab_path": "g/p", "release_branch": "stage"}, "h")[0], "stage")

    def test_missing_branch_raises(self):
        gl = FakeGitLab(set())
        with self.assertRaises(RuntimeError):
            gl.release_base({"gitlab_path": "g/p"}, "h")


if __name__ == "__main__":
    unittest.main()
