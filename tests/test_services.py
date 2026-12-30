import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import watcher  # noqa: E402


class StartServicesTest(unittest.TestCase):
    def test_no_services(self):
        self.assertEqual(watcher.start_services({}), "")

    def test_command_runs_and_wait_url_missing(self):
        sv = {"cmd": ["true"], "timeout": 30}
        self.assertEqual(watcher.start_services({"services": sv}), "")

    def test_command_fails(self):
        sv = {"cmd": ["false"], "timeout": 1}
        self.assertIn("не вдалося", watcher.start_services({"services": sv}))

    def test_require_url_unreachable(self):
        sv = {"cmd": ["true"], "require_urls": ["http://127.0.0.1:1/"]}
        self.assertIn("VPN", watcher.start_services({"services": sv}))


if __name__ == "__main__":
    unittest.main()
