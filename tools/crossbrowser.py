"""Cross-browser Testing: ті самі безпечні кейси Assertion Engine у Firefox і WebKit, порівняння з основним браузером (Chrome). Без LLM.

Беруться кейси, що вже виконувались в основному запуску (passed чи failed), у порядку пріоритету, до `crossbrowser_max_cases`. Для кожного
додаткового браузера запускається той самий tools/asserter.js із QA_BROWSER=<браузер>. Якщо браузер не встановлено, нічого не ставиться мовчки:
у звіті буде підказка `npx playwright install <браузер>`.
Вердикти за кейсом:
  same              усі браузери дали той самий статус
  browser_specific  в основному браузері passed, а в іншому failed: баг, специфічний для браузера (кандидат для перевірки людиною)
  primary_only      в основному failed, а в іншому passed
  inconclusive      в іншому браузері error чи blocked: порівняння нічого не доводить
Результати пишуться у assertions/<run_id>/browsers/<браузер>/ і crossbrowser.json; основні результати запуску не змінюються.
"""
import datetime as dt
import json
import os
import subprocess

import asserter
import explorer
import planner

SUPPORTED = ("chromium", "firefox", "webkit")
HINT = "npx playwright install %s"


def pick_cases(doc, plan, cfg):
    cases = {c["id"]: c for c in plan.get("cases", [])}
    rows = [(r, cases[r["plan_id"]]) for r in doc["results"] if r["status"] in ("passed", "failed") and r["plan_id"] in cases]
    rows.sort(key=lambda rc: planner.PRIORITIES.index(rc[0]["priority"]))
    return rows[:int(cfg.get("crossbrowser_max_cases", 30))]


def verdict(primary, other):
    if other in ("error", "blocked", "skipped", None):
        return "inconclusive"
    if primary == other:
        return "same"
    if primary == "passed" and other == "failed":
        return "browser_specific"
    if primary == "failed" and other == "passed":
        return "primary_only"
    return "inconclusive"


def run_matrix(proj_dir, project, cfg, tests_dir, run_id=None, node="node", base_env=None, runner=subprocess.run, now=None):
    """Повертає (документ, помилка). Основний запуск має існувати: спершу --assert."""
    doc, run_dir = asserter.load_run(proj_dir, run_id)
    if not doc:
        return None, "немає результатів Assertion Engine (спершу запусти --assert)"
    if not explorer.host_allowed(cfg, project):
        return None, "хост %s не дозволений" % project.get("url")
    plan = None
    for path in (os.path.join(run_dir, "test-plan.snapshot.json"), os.path.join(proj_dir, "test-plan.json")):
        plan = asserter._read_json(path)
        if plan:
            break
    if not plan:
        return None, "немає плану, за яким виконано запуск"
    primary_name = cfg.get("browser") or "chrome"
    browsers = [b for b in (cfg.get("crossbrowser_browsers") or ["firefox", "webkit"]) if b in SUPPORTED and b != primary_name]
    if not browsers:
        return None, "не задано додаткових браузерів (crossbrowser_browsers)"
    picked = pick_cases(doc, plan, cfg)
    if not picked:
        return None, "немає кейсів, виконаних в основному запуску"
    state = os.path.join(tests_dir, ".auth", "state.json")
    meta, per_browser = [], {}
    for b in browsers:
        bdir = os.path.join(run_dir, "browsers", b)
        os.makedirs(bdir, exist_ok=True)
        files = {"cases": os.path.join(bdir, "cases.json"), "node_out": os.path.join(bdir, "results.node.json"), "shots": os.path.join(bdir, "screenshots"),
                 "logs": os.path.join(bdir, "logs"), "state": state if os.path.exists(state) else "", "traces": os.path.join(bdir, "traces"), "axe": asserter.axe_path(tests_dir)}
        asserter._write(files["cases"], json.dumps([asserter.case_payload(c) for _r, c in picked], ensure_ascii=False, indent=1))
        env = asserter.build_env(base_env if base_env is not None else os.environ, project, cfg, files)
        env["QA_BROWSER"] = b
        problem = ""
        try:
            r = runner([node, asserter.SCRIPT], cwd=tests_dir, env=env, capture_output=True, text=True, timeout=int(float(cfg.get("asserter_budget_min", 10)) * 60) + 120)
            if r.returncode != 0:
                problem = ((r.stderr or r.stdout or "")[-200:]).strip()
        except subprocess.TimeoutExpired:
            problem = "не вклався в час"
        except OSError as ex:
            problem = "не запустився: %s" % ex
        nd = asserter._read_json(files["node_out"]) or {}
        if str(nd.get("fatal") or "").startswith("browser_not_installed"):
            meta.append({"browser": b, "available": False, "hint": HINT % b})
            continue
        meta.append({"browser": b, "available": True, "problem": problem})
        per_browser[b] = {c.get("plan_id"): c for c in nd.get("cases", []) if isinstance(c, dict)}
    rows = []
    for r, case in picked:
        row = {"plan_id": r["plan_id"], "title": r.get("title"), "priority": r.get("priority"), "page": r.get("page"), "statuses": {primary_name: r["status"]}, "verdicts": {}}
        for b, res in per_browser.items():
            other = (res.get(r["plan_id"]) or {}).get("status")
            row["statuses"][b] = other or "error"
            row["verdicts"][b] = verdict(r["status"], other)
            if row["verdicts"][b] == "browser_specific":
                row.setdefault("details", {})[b] = (res.get(r["plan_id"]) or {}).get("failure_reason")
        rows.append(row)
    counts = {v: sum(1 for row in rows for x in row["verdicts"].values() if x == v) for v in ("same", "browser_specific", "primary_only", "inconclusive")}
    redact = asserter.make_redactor(project, cfg)
    out = redact({"schema_version": 1, "run_id": doc["run_id"], "created": (now or dt.datetime.now()).isoformat(timespec="seconds"), "primary": primary_name,
                  "browsers": meta, "cases": len(rows), "counts": counts, "rows": rows})
    asserter._write(os.path.join(run_dir, "crossbrowser.json"), json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    asserter._write(os.path.join(run_dir, "crossbrowser-summary.md"), summary_md(out))
    return out, None


def summary_md(doc):
    c = doc["counts"]
    L = ["# Міжбраузерні перевірки: запуск `%s`" % doc["run_id"], "", "Основний браузер: **%s**. Кейсів: %d." % (doc["primary"], doc["cases"]), "", "## Браузери"]
    for b in doc["browsers"]:
        L.append("- %s: %s" % (b["browser"], "виконано" + ((", проблема: " + b["problem"]) if b.get("problem") else "") if b["available"] else "НЕ встановлено, виконай `%s`" % b["hint"]))
    L += ["", "## Підсумок", "- однаково: %d" % c["same"], "- специфічні для браузера (passed в основному, failed в іншому): %d" % c["browser_specific"],
          "- лише в основному: %d" % c["primary_only"], "- нічого не доведено: %d" % c["inconclusive"], "", "## Розбіжності"]
    diffs = [row for row in doc["rows"] if any(v in ("browser_specific", "primary_only") for v in row["verdicts"].values())]
    for row in diffs:
        L.append("- `%s` [%s] %s: %s" % (row["plan_id"], row["priority"], row["title"], ", ".join("%s=%s" % (b, s) for b, s in row["statuses"].items())))
        for b, why in (row.get("details") or {}).items():
            L.append("  - %s: %s" % (b, why))
    if not diffs:
        L.append("- Розбіжностей немає.")
    return "\n".join(L) + "\n"
