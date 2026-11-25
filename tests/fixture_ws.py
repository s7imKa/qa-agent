"""Спільне для браузерних фікстурних тестів: ізольована робоча папка tests/ із symlink на node_modules реального проєкту.
Так тести ніколи не читають і не пишуть у справжню projects/*/tests (зокрема .auth/state.json із реальною сесією)."""
import glob
import json
import os

ROOT = os.path.join(os.path.dirname(__file__), "..")


def node_modules():
    found = sorted(glob.glob(os.path.join(ROOT, "projects", "*", "tests", "node_modules", "@playwright", "test", "package.json")))
    return [os.path.dirname(os.path.dirname(os.path.dirname(p))) for p in found]


def make_workspace(parent, state=None):
    tests = os.path.join(parent, "tests")
    os.makedirs(tests, exist_ok=True)
    nm = node_modules()
    if nm and not os.path.exists(os.path.join(tests, "node_modules")):
        os.symlink(nm[0], os.path.join(tests, "node_modules"))
    if state is not None:
        os.makedirs(os.path.join(tests, ".auth"), exist_ok=True)
        with open(os.path.join(tests, ".auth", "state.json"), "w", encoding="utf-8") as f:
            json.dump(state, f)
    return tests
