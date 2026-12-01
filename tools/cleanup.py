#!/usr/bin/env python3
"""QA Cleanup: прибирає старі артефакти в projects/*. Без --apply лише показує, що зробив би.

У Jira тільки читає статус задач: нічого не створює, не змінює і не перетягує.
Лише стандартна бібліотека.
"""
import argparse
import os
import shutil
import sys
import time
import urllib.parse

import jira
import watcher

KEEP_DAYS = 5
KEEP_REPORTS = 10
ARCHIVE_SEVERITIES = ("critical", "major")


def jira_checker(cfg, project):
    """Функція «ключ -> чи задача в Done». Будь-яка помилка означає «відкрита», щоб нічого не загубити."""
    jc = jira.resolve(cfg, project)
    cache = {}

    def is_done(key):
        if not jc:
            return False
        if key not in cache:
            url = "%s/rest/api/2/issue/%s?fields=status" % (jc["url"].rstrip("/"), urllib.parse.quote(key))
            try:
                status = watcher.http("GET", url, jira.headers(jc))["fields"]["status"]
                cache[key] = status["statusCategory"]["key"] == "done"
            except Exception as ex:
                print("  ! Jira %s недоступна (%s): вважаю відкритою" % (key, getattr(ex, "code", None) or ex))
                cache[key] = False
        return cache[key]

    return is_done


def inside(path, folder):
    return os.path.realpath(path).startswith(os.path.realpath(folder) + os.sep)


def run_bugs(proj_dir, run_dir):
    """Баги прогону з report.md, bugs.json прогону і спільного bugs.json проєкту.

    Той самий баг може бути в кількох джерелах: позначки (jira, not_bug) і скріншоти об'єднуються.
    """
    saved = watcher.load_json(os.path.join(run_dir, "bugs.json"), [])
    # у спільному реєстрі id повторюються між прогонами, тому прив'язка тільки за шляхом скріншота
    shared = [b for b in watcher.load_json(os.path.join(proj_dir, "bugs.json"), [])
              if any(inside(s, run_dir) for s in b.get("shots") or [])]
    bugs = {}
    for b in watcher.parse_bugs(os.path.join(run_dir, "report.md")) + saved + shared:
        merged = bugs.setdefault(b["id"], {"id": b["id"], "severity": "", "jira": None, "not_bug": False, "shots": set()})
        merged["severity"] = b.get("severity") or merged["severity"]
        merged["jira"] = b.get("jira") or merged["jira"]
        merged["not_bug"] = b.get("not_bug") or merged["not_bug"]
        merged["shots"].update(os.path.realpath(s) for s in b.get("shots") or [])
    return list(bugs.values())


def is_open(bug, is_done):
    if bug["not_bug"]:
        return False
    return not (bug["jira"] and is_done(bug["jira"]))


def old_files(folder, deadline):
    for root, _, names in os.walk(folder):
        for name in sorted(names):
            path = os.path.join(root, name)
            if not os.path.islink(path) and os.path.getmtime(path) < deadline:
                yield path


def plan_project(proj_dir, is_done, running_dir, deadline):
    """Список дій [(дія, шлях, причина)]. Нічого не змінює."""
    actions = []
    reports = os.path.join(proj_dir, "reports")
    runs = sorted((os.path.join(reports, d) for d in os.listdir(reports)), reverse=True) if os.path.isdir(reports) else []
    runs = [r for r in runs if os.path.isdir(r) and not os.path.islink(r)]

    for index, run_dir in enumerate(runs):
        # перепровірка працює в підпапці прогону, тому захищаємо й батьківську
        if running_dir and (running_dir + os.sep).startswith(os.path.realpath(run_dir) + os.sep):
            continue
        bugs = run_bugs(proj_dir, run_dir)
        # статус у Jira питаємо лише там, де від нього щось залежить
        shots_dir = os.path.join(run_dir, "screenshots")
        aged = list(old_files(shots_dir, deadline))
        is_extra = index >= KEEP_REPORTS
        open_bugs = [b for b in bugs if is_open(b, is_done)] if aged or is_extra else []

        if is_extra and not open_bugs:
            important = [b["id"] for b in bugs if not b["not_bug"] and b["severity"] in ARCHIVE_SEVERITIES]
            if important:
                actions.append(("archive", run_dir, "закриті важливі баги: %s" % ", ".join(important)))
            else:
                actions.append(("delete", run_dir, "старший за %d останніх звітів" % KEEP_REPORTS))
            continue

        protected = set().union(*(b["shots"] for b in open_bugs))
        actions += [("delete", path, "старший за %d днів" % KEEP_DAYS)
                    for path in aged if os.path.realpath(path) not in protected]

    test_results = os.path.join(proj_dir, "tests", "test-results")
    actions += [("delete", path, "артефакт тестів, старший за %d днів" % KEEP_DAYS)
                for path in old_files(test_results, deadline)]

    # клон коду потрібен тільки під час прогону
    if not running_dir:
        for parent in [proj_dir] + runs:
            for name in ("code", "code.tmp"):
                path = os.path.join(parent, name)
                if os.path.isdir(path) and not os.path.islink(path):
                    actions.append(("delete", path, "залишок клону коду"))
    return actions


def apply_action(proj_dir, action, path):
    if not inside(path, proj_dir):
        raise RuntimeError("шлях поза проєктом: %s" % path)
    if action == "archive":
        archive = os.path.join(proj_dir, "archive")
        os.makedirs(archive, exist_ok=True)
        target = os.path.join(archive, os.path.basename(path))
        if os.path.exists(target):
            raise RuntimeError("в архіві вже є %s" % target)
        shutil.move(path, target)
    elif os.path.isdir(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def main():
    parser = argparse.ArgumentParser(description="Очищення старих QA-даних.")
    parser.add_argument("project", nargs="?", help="назва проєкту (за замовчуванням усі)")
    parser.add_argument("--apply", action="store_true", help="виконати; без прапорця лише показати")
    args = parser.parse_args()

    cfg = watcher.config()
    if args.project and not watcher.find_project(cfg, args.project):
        sys.exit("Нема проєкту %s" % args.project)
    running = watcher.load_json(watcher.RUNNING, {}).get("run_dir")
    running = os.path.realpath(running) if running else None
    deadline = time.time() - KEEP_DAYS * 86400
    failed = 0

    for project in cfg["projects"]:
        if args.project and project["name"] != args.project:
            continue
        proj_dir = os.path.join(watcher.PROJECTS, project["name"])
        actions = plan_project(proj_dir, jira_checker(cfg, project), running, deadline)
        print("%s: %s" % (project["name"], "дій: %d" % len(actions) if actions else "нема чого прибирати"))
        for action, path, reason in actions:
            print("  %-7s %s (%s)" % (action, os.path.relpath(path, proj_dir), reason))
            if args.apply:
                try:
                    apply_action(proj_dir, action, path)
                except (OSError, RuntimeError) as ex:
                    failed += 1
                    print("  ! не вдалось: %s" % ex)

    if not args.apply:
        print("\nНічого не змінено. Щоб виконати: --apply")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
