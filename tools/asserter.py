"""Assertion Engine: виконує assertions із test-plan.json у браузері й перевіряє фактичний результат. Лише стандартна бібліотека.

Цей модуль керує процесом: відбирає дозволені кейси, запускає tools/asserter.js (Playwright), зводить результати з тим, що
було пропущено за політикою, і пише results.json та summary.md у projects/<назва>/assertions/<run_id>/. Кожен запуск у власній
папці, попередні результати не перезаписуються. Самі перевірки роблять asserter.js і guard.js.

Політика (чому кейс пропускається):
  destructive=true, execution_mode!=auto, needs_human_review=true, немає assertions. Такі кейси рушій не виконує ніколи.
Статуси: passed, failed (баг сайту), blocked (умови не виконані), skipped (політика/ліміт), error (збій інфраструктури чи тесту).
Таймаут навігації, падіння браузера й перевищення часу кейса це error/infrastructure, а не баг сайту.
"""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import urllib.parse

import evidence
import explorer
import planner

SCHEMA_VERSION = 1
STATUSES = ("passed", "failed", "blocked", "skipped", "error")
AXE_VERSION = "4.10.2"
SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "asserter.js")
DIR_NAME = "assertions"
RUN_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{6}(-\d+)?$")
ID_RE = re.compile(r"^TP-[A-Z]{3}-[0-9a-f]{8}$")
DEFAULTS = {"asserter_max_cases": 60, "asserter_case_timeout_sec": 45, "asserter_budget_min": 10, "asserter_nav_timeout_sec": 20,
            "asserter_retries": 1, "asserter_keep_runs": 10}
SKIP_TEXT = {
    "destructive": "Кейс destructive: рушій його ніколи не виконує",
    "manual_review": "execution_mode=manual_review: виконує лише людина",
    "needs_human_review": "Очікуваний результат невідомий (needs_human_review): потрібна людина",
    "no_assertions": "У кейса немає машинних assertions: нічого перевіряти автоматично",
    "limit": "Перевищено ліміт кількості кейсів за запуск (asserter_max_cases)",
}
_SECRET_RES = [
    (re.compile(r"Bearer\s+[A-Za-z0-9._~+/-]+=*", re.I), "Bearer REDACTED"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}"), "JWT_REDACTED"),
    (re.compile(r"((?:token|password|passwd|pwd|secret|api[_-]?key|apikey|authorization|session(?:id)?|sid|signature|sig)[\"']?\s*[:=]\s*[\"']?)[^\s\"'&,;]+", re.I), r"\1REDACTED"),
]


def _cfg(cfg, key):
    return cfg.get(key, DEFAULTS[key])


def make_redactor(project, cfg):
    """Заміна відомих секретів (пароль проєкту, токени з config.json) і типових шаблонів секретів у будь-якому тексті результатів."""
    secrets = []
    login = (project or {}).get("login") or {}
    for v in (login.get("password"), login.get("username"), cfg.get("gitlab_token"), cfg.get("telegram_bot_token"),
              ((project or {}).get("jira") or {}).get("api_token")):
        if isinstance(v, str) and len(v) >= 4:
            secrets.append(v)

    def redact(value):
        if isinstance(value, str):
            for s in secrets:
                value = value.replace(s, "REDACTED")
            for rx, rep in _SECRET_RES:
                value = rx.sub(rep, value)
            return value
        if isinstance(value, list):
            return [redact(x) for x in value]
        if isinstance(value, dict):
            return {k: redact(v) for k, v in value.items()}
        return value
    return redact


# ---------------------------------------------------------------- відбір кейсів
def skip_reason(case):
    """Код причини, чому кейс не можна виконувати автоматично, або None. Перевірка destructive стоїть першою."""
    if case.get("destructive"):
        return "destructive"
    if case.get("execution_mode") != "auto":
        return "manual_review"
    if case.get("needs_human_review"):
        return "needs_human_review"
    if not case.get("assertions"):
        return "no_assertions"
    return None


def _skipped(case, code, status="skipped", klass="policy", text=None):
    return {"plan_id": case["id"], "title": case["title"], "page": case["page"], "category": case["category"], "priority": case["priority"],
            "status": status, "failure_class": klass, "failure_reason": text or SKIP_TEXT.get(code, code), "skip_reason": code,
            "expected": [e["text"] for e in case.get("expected_results") or []], "actual": "", "attempts": 0, "assertions": [],
            "steps_completed": [], "console_errors": [], "network_errors": [], "screenshot": None, "log": None}


def select_cases(plan, cfg, has_state):
    """(кейси для виконання, результати пропущених) у порядку пріоритету. Нічого не виконується, лише відбір."""
    runnable, skipped = [], {}
    for case in plan["cases"]:
        code = skip_reason(case)
        if code:
            skipped[case["id"]] = _skipped(case, code)
        elif case.get("requires_auth") and not has_state:
            skipped[case["id"]] = _skipped(case, "no_auth_state", "blocked", "precondition",
                                           "Кейс потребує входу, а збереженої сесії (tests/.auth/state.json) нема")
        else:
            runnable.append(case)
    runnable.sort(key=lambda c: planner.PRIORITIES.index(c["priority"]))  # стабільне сортування: порядок плану в межах пріоритету
    limit = int(_cfg(cfg, "asserter_max_cases"))
    for case in runnable[limit:]:
        skipped[case["id"]] = _skipped(case, "limit")
    return runnable[:limit], skipped


def axe_path(tests_dir):
    p = os.path.join(tests_dir, "node_modules", "axe-core", "axe.min.js")
    return p if os.path.isfile(p) else ""


def needs_axe(cases):
    return any(a.get("type") == "axe_no_violations" for c in cases for a in c.get("assertions") or [])


def ensure_axe(tests_dir, cfg, runner=subprocess.run):
    """axe-core потрібен лише кейсам доступності. Якщо пакета нема й дозволено asserter_install_axe, ставимо його в tests/ без запису в package.json.
    Повертає (шлях | "", помилка | None). Без пакета кейси доступності стануть blocked із підказкою, а не помилкою тесту."""
    found = axe_path(tests_dir)
    if found:
        return found, None
    if not cfg.get("asserter_install_axe", True):
        return "", "axe-core не встановлено (asserter_install_axe вимкнено)"
    env = {k: os.environ[k] for k in ("PATH", "HOME", "LANG", "TMPDIR", "USER") if k in os.environ}
    try:
        r = runner(["npm", "install", "--no-save", "--no-audit", "--no-fund", "--loglevel=error", "axe-core@" + AXE_VERSION], cwd=tests_dir, env=env,
                   capture_output=True, text=True, timeout=300)
    except (OSError, subprocess.TimeoutExpired) as ex:
        return "", "npm install axe-core не вдався: %s" % ex
    if r.returncode != 0:
        return "", "npm install axe-core: " + ((r.stderr or r.stdout or "помилка")[-200:]).strip()
    return axe_path(tests_dir), None


def load_run(proj_dir, run_id=None):
    """Результати запуску (останнього чи вказаного) і його папка. (None, None), якщо їх нема чи run_id некоректний."""
    if run_id and not RUN_RE.match(run_id):
        return None, None
    doc = load_latest(proj_dir) if not run_id else _read_json(os.path.join(proj_dir, DIR_NAME, run_id, "results.json"))
    return (doc, os.path.join(proj_dir, DIR_NAME, doc["run_id"])) if doc else (None, None)


def case_payload(case):
    """Усе, що отримує браузерний рушій. Без секретів: у плані лише плейсхолдери."""
    keys = ("id", "title", "page", "category", "priority", "requires_auth", "steps", "assertions", "test_data")
    out = {k: case[k] for k in keys}
    if case.get("state"):
        out["state"] = case["state"]  # стан SPA: маршрут і шлях навігації, який рушій відтворює кліками
    return out


# ---------------------------------------------------------------- запуск
def allowed_hosts(cfg):
    return [str(h).lower().strip() for h in (cfg.get("asserter_allowed_hosts") or []) if str(h).strip()]


def build_env(base_env, project, cfg, files):
    keep = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER", "SHELL")
    env = {k: base_env[k] for k in keep if k in base_env}
    env.update({
        "BASE_URL": project["url"], "ASSERT_CASES": files["cases"], "ASSERT_OUT": files["node_out"], "ASSERT_SHOTS": files["shots"],
        "ASSERT_LOGS": files["logs"], "ASSERT_STATE": files["state"], "ASSERT_ALLOWED_HOSTS": json.dumps(allowed_hosts(cfg)),
        "ASSERT_DISMISS": json.dumps([str(x) for x in (cfg.get("asserter_dismiss_buttons") or [])]),
        "ASSERT_CASE_TIMEOUT_MS": str(int(float(_cfg(cfg, "asserter_case_timeout_sec")) * 1000)),
        "ASSERT_BUDGET_MS": str(int(float(_cfg(cfg, "asserter_budget_min")) * 60000)),
        "ASSERT_NAV_TIMEOUT_MS": str(int(float(_cfg(cfg, "asserter_nav_timeout_sec")) * 1000)), "ASSERT_RETRIES": str(int(_cfg(cfg, "asserter_retries"))),
        "QA_BROWSER": "chromium" if cfg.get("browser") == "chromium" else "chrome",
        "ASSERT_TRACE": "1" if cfg.get("asserter_trace") else "0", "ASSERT_TRACES": files.get("traces", ""), "ASSERT_AXE_PATH": files.get("axe", ""),
    })
    spa = explorer.spa_settings(project, cfg)  # ті самі правила безпеки SPA, що й в Explorer
    env["ASSERT_SPA_ALLOW"] = json.dumps(spa["allow_texts"])
    env["ASSERT_SPA_DENY"] = json.dumps(spa["deny_texts"])
    env["ASSERT_POST_ALLOWLIST"] = json.dumps(spa["post_allowlist"])  # порожній за замовчуванням: усі не-GET блокуються
    return env


def _new_run_dir(proj_dir, now):
    base = os.path.join(proj_dir, DIR_NAME)
    os.makedirs(base, exist_ok=True)
    stamp = now.strftime("%Y-%m-%d_%H%M%S")
    run_id, n = stamp, 1
    while os.path.exists(os.path.join(base, run_id)):  # попередній запуск ніколи не перезаписується
        n += 1
        run_id = "%s-%d" % (stamp, n)
    path = os.path.join(base, run_id)
    os.makedirs(path)
    return run_id, path


def prune_runs(proj_dir, keep):
    base = os.path.join(proj_dir, DIR_NAME)
    try:
        runs = sorted(d for d in os.listdir(base) if RUN_RE.match(d) and os.path.isdir(os.path.join(base, d)))
    except OSError:
        return []
    old = runs[:-keep] if keep > 0 and len(runs) > keep else []
    for d in old:
        shutil.rmtree(os.path.join(base, d), ignore_errors=True)
    return old


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def _actual(res):
    bad = [a for a in res.get("assertions") or [] if a.get("status") != "passed"]
    if res["status"] == "passed":
        return "усі перевірки (%d) пройдено" % len(res.get("assertions") or [])
    if bad:
        return "; ".join("%s: %s" % (a.get("type"), json.dumps(a.get("actual"), ensure_ascii=False) if a.get("actual") is not None else (a.get("note") or "")) for a in bad[:3])
    return res.get("failure_reason") or ""


def merge(plan, skipped, ran_cases, node_doc, node_problem, run_id, redact):
    """Зводить усе в один список результатів у порядку плану. Кейс, який рушій не встиг повернути, стає error/infrastructure."""
    reported = {c.get("plan_id"): c for c in (node_doc or {}).get("cases", []) if isinstance(c, dict)}
    out = []
    for case in plan["cases"]:
        cid = case["id"]
        if cid in skipped:
            res = skipped[cid]
        elif cid in reported:
            r = reported[cid]
            res = {"plan_id": cid, "title": case["title"], "page": case["page"], "category": case["category"], "priority": case["priority"],
                   "expected": [e["text"] for e in case.get("expected_results") or []]}
            res.update({k: v for k, v in r.items() if k != "plan_id"})
            res["status"] = res["status"] if res.get("status") in STATUSES else "error"
            res["actual"] = _actual(res)
        else:
            res = _skipped(case, "not_reported", "error", "infrastructure",
                           "Рушій не повернув результат (процес зупинено чи впав)%s" % ((": " + node_problem) if node_problem else ""))
        out.append(res)
    return redact(out)


def counts(results):
    by_status = {s: 0 for s in STATUSES}
    by_class, by_prio = {}, {p: {s: 0 for s in STATUSES} for p in planner.PRIORITIES}
    for r in results:
        by_status[r["status"]] += 1
        by_prio[r["priority"]][r["status"]] += 1
        if r.get("failure_class") and r["status"] != "passed":
            by_class[r["failure_class"]] = by_class.get(r["failure_class"], 0) + 1
    return {"total": len(results), "by_status": by_status, "by_priority": by_prio, "by_failure_class": by_class}


def summary_md(doc):
    c, res = doc["counts"], doc["results"]
    L = ["# Результати автоматичних перевірок: %s" % (doc["project"] or "—"), "",
         "Запуск `%s`, початок %s, завершення %s. План від %s (карта сайту `%s`)." % (doc["run_id"], doc["started"], doc["finished"], doc["plan"]["generated"], doc["plan"]["crawl_id"] or "—"),
         "", "## Підсумок", "- Усього сценаріїв у плані: **%d**" % c["total"]]
    L += ["- %s: %d" % (s, c["by_status"][s]) for s in STATUSES]
    L += ["", "## За пріоритетами", "| Пріоритет | " + " | ".join(STATUSES) + " |", "|---|" + "---|" * len(STATUSES)]
    L += ["| %s | %s |" % (p, " | ".join(str(c["by_priority"][p][s]) for s in STATUSES)) for p in planner.PRIORITIES]
    real = [r for r in res if r["status"] == "failed"]
    L += ["", "## Реальні помилки сайту (%d)" % len(real)]
    for r in real:
        low = " ⚠ потребує перевірки (локатор з карти міг застаріти)" if r.get("confidence") == "low" else ""
        L.append("- `%s` [%s] %s (`%s`): %s%s" % (r["plan_id"], r["priority"], r["title"], r["page"], r["failure_reason"], low))
        if r.get("screenshot"):
            L.append("  - скріншот: `%s`, лог: `%s`" % (r["screenshot"], r.get("log")))
    if not real:
        L.append("- Немає.")
    infra = [r for r in res if r["status"] == "error"]
    L += ["", "## Проблеми інфраструктури й тестів (%d), це не баги сайту" % len(infra)]
    L += ["- `%s` [%s] клас %s: %s (спроб: %s)" % (r["plan_id"], r["priority"], r.get("failure_class"), r["failure_reason"], r.get("attempts")) for r in infra] or ["- Немає."]
    blk = [r for r in res if r["status"] == "blocked"]
    L += ["", "## Заблоковано (%d)" % len(blk)]
    L += ["- `%s` %s: %s" % (r["plan_id"], r["title"], r["failure_reason"]) for r in blk] or ["- Немає."]
    human = [r for r in res if r["status"] == "skipped" and r.get("skip_reason") in ("destructive", "manual_review", "needs_human_review")]
    L += ["", "## Потребують людини (%d)" % len(human)]
    L += ["- `%s` [%s] %s: %s" % (r["plan_id"], r["priority"], r["title"], r["failure_reason"]) for r in human[:40]] or ["- Немає."]
    if len(human) > 40:
        L.append("- … ще %d у results.json" % (len(human) - 40))
    other = [r for r in res if r["status"] == "skipped" and r.get("skip_reason") not in ("destructive", "manual_review", "needs_human_review")]
    if other:
        L += ["", "## Пропущено з інших причин (%d)" % len(other)] + ["- `%s`: %s" % (r["plan_id"], r["failure_reason"]) for r in other[:20]]
    if doc.get("run_problem"):
        L += ["", "## Проблема запуску", "- " + doc["run_problem"]]
    return "\n".join(L) + "\n"


def run(proj_dir, project, cfg, tests_dir, node="node", base_env=None, runner=subprocess.run, now=None):
    """Повний цикл. Повертає (документ результатів, помилка). Помилка означає, що нічого не виконувалось."""
    plan = planner.load_plan(proj_dir)
    if not plan or not plan.get("cases"):
        return None, "немає test-plan.json (спершу мають відпрацювати Site Explorer і Test Planner)"
    errs = planner.validate(plan)
    if errs:
        return None, "test-plan.json не пройшов перевірку схеми: " + "; ".join(errs[:3])
    if not explorer.host_allowed(cfg, project):
        return None, "хост %s не дозволений (explorer_allowed_hosts чи --explore)" % project.get("url")
    if not re.match(r"^https?://", project.get("url") or ""):
        return None, "url проєкту має бути http(s)"
    plan_host = (urllib.parse.urlsplit(plan.get("base_url") or "").hostname or "").lower()
    project_host = (urllib.parse.urlsplit(project["url"]).hostname or "").lower()
    if plan_host and plan_host != project_host:  # план збудовано для іншого хоста: не виконуємо його проти поточного
        return None, "план побудовано для %s, а проєкт зараз на %s: перегенеруй план (--plan)" % (plan_host, project_host)
    now = now or dt.datetime.now()
    state = os.path.join(tests_dir, ".auth", "state.json")
    has_state = os.path.exists(state)
    runnable, skipped = select_cases(plan, cfg, has_state)
    run_id, run_dir = _new_run_dir(proj_dir, now)
    files = {"cases": os.path.join(run_dir, "cases.json"), "node_out": os.path.join(run_dir, "results.node.json"),
             "shots": os.path.join(run_dir, "screenshots"), "logs": os.path.join(run_dir, "logs"), "state": state if has_state else "",
             "traces": os.path.join(run_dir, "traces"), "axe": ""}
    started = now.isoformat(timespec="seconds")
    problem = ""
    node_doc = None
    # знімок плану, за яким виконано запуск: test-plan.json пізніше перегенерується, а результати мають лишитись зіставними
    _write(os.path.join(run_dir, "test-plan.snapshot.json"), json.dumps(plan, ensure_ascii=False, indent=1) + "\n")
    if runnable and needs_axe(runnable):
        files["axe"], axe_err = ensure_axe(tests_dir, cfg, runner=subprocess.run)
        if axe_err:
            problem = (problem + "; " if problem else "") + axe_err
    if runnable:
        _write(files["cases"], json.dumps([case_payload(c) for c in runnable], ensure_ascii=False, indent=1))
        env = build_env(base_env if base_env is not None else os.environ, project, cfg, files)
        timeout = int(float(_cfg(cfg, "asserter_budget_min")) * 60) + 120
        try:
            r = runner([node, SCRIPT], cwd=tests_dir, env=env, capture_output=True, text=True, timeout=timeout)
            if r.returncode != 0:
                problem = "рушій завершився з кодом %s: %s" % (r.returncode, ((r.stderr or r.stdout or "")[-200:]).strip())
        except subprocess.TimeoutExpired:
            problem = "рушій не вклався в час (%d с); збережено часткові результати" % timeout
        except OSError as ex:
            problem = "рушій не запустився: %s" % ex
        node_doc = _read_json(files["node_out"])  # часткові результати читаємо й після збою
        if node_doc is None:
            problem = problem or "рушій не лишив результатів"
    redact = make_redactor(project, cfg)
    results = merge(plan, skipped, runnable, node_doc, problem, run_id, redact)
    for r in results:  # шляхи до доказів відносно папки запуску; лише якщо файли справді є
        if r.get("screenshot") and not os.path.exists(os.path.join(run_dir, r["screenshot"])):
            r["screenshot"] = None
        if r.get("trace") and not os.path.exists(os.path.join(run_dir, r["trace"])):
            r["trace"] = None
        lg = os.path.join("logs", "%s.json" % r["plan_id"])
        r["log"] = lg if os.path.exists(os.path.join(run_dir, lg)) else None
    doc = {"schema_version": SCHEMA_VERSION, "run_id": run_id, "project": project.get("name") or "", "base_url": project["url"],
           "started": started, "finished": dt.datetime.now().isoformat(timespec="seconds"),
           "plan": {"generated": plan.get("generated"), "crawl_id": (plan.get("site_map") or {}).get("crawl_id", ""), "total": len(plan["cases"])},
           "limits": {"max_cases": int(_cfg(cfg, "asserter_max_cases")), "case_timeout_sec": float(_cfg(cfg, "asserter_case_timeout_sec")),
                      "budget_min": float(_cfg(cfg, "asserter_budget_min")), "retries": int(_cfg(cfg, "asserter_retries")),
                      "allowed_hosts": allowed_hosts(cfg)},
           "run_problem": redact(problem), "counts": counts(results), "results": results}
    _write(os.path.join(run_dir, "results.json"), json.dumps(doc, ensure_ascii=False, indent=1) + "\n")
    try:  # Evidence Collector: індекс доказів і пакети для кейсів, що впали; збій збирання не губить результати
        evidence.collect(run_dir, doc, plan, redact)
    except Exception as ex:  # noqa: BLE001
        doc["run_problem"] = (doc.get("run_problem") or "") + " Evidence Collector: %s" % ex
    _write(os.path.join(run_dir, "summary.md"), summary_md(doc))
    _write(os.path.join(proj_dir, DIR_NAME, "latest.json"), json.dumps({"run_id": run_id}) + "\n")
    for leftover in ("cases.json",):  # службовий файл із кейсами зайвий: усе є в results.json
        try:
            os.remove(os.path.join(run_dir, leftover))
        except OSError:
            pass
    prune_runs(proj_dir, int(_cfg(cfg, "asserter_keep_runs")))
    return doc, None


def load_latest(proj_dir):
    ptr = _read_json(os.path.join(proj_dir, DIR_NAME, "latest.json"))
    if not ptr or not RUN_RE.match(str(ptr.get("run_id"))):
        return None
    return _read_json(os.path.join(proj_dir, DIR_NAME, ptr["run_id"], "results.json"))


def prompt_block(doc, max_chars=4500):
    """Що повідомити Claude: реальні падіння й проблеми запуску, щоб він не повторював пройдене. Текст сайту санітизується й іде у фенсі."""
    if not doc:
        return ""
    c = doc["counts"]
    head = ["## Автоматичні перевірки (Assertion Engine)",
            "Рушій уже виконав безпечні кейси плану в браузері. НЕ повторюй кейси зі статусом passed. Для failed відтвори проблему сам і, якщо "
            "вона підтвердилась, заведи баг з `plan_id`. Статус error це збій інфраструктури чи тесту, а не баг сайту. Повні результати: "
            "assertions/%s/results.json у папці проєкту." % doc["run_id"], explorer.FENCE_OPEN]
    s = c["by_status"]
    body = ["Кейсів: %d. passed %d, failed %d, blocked %d, skipped %d, error %d." % (c["total"], s["passed"], s["failed"], s["blocked"], s["skipped"], s["error"])]
    fails = [r for r in doc["results"] if r["status"] == "failed"]
    if fails:
        body.append("")
        body.append("Невдалі перевірки:")
    for r in fails[:15]:
        low = " [низька впевненість: можливо застарілий локатор]" if r.get("confidence") == "low" else ""
        body.append("- %s %s (%s): %s%s" % (r["plan_id"], explorer.sanitize(r["page"], 60), explorer.sanitize(r["title"], 80), explorer.sanitize(r["failure_reason"], 220), low))
    infra = [r for r in doc["results"] if r["status"] == "error"]
    if infra:
        body.append("")
        body.append("Збої інфраструктури чи тесту (%d, не баги): " % len(infra) + ", ".join(r["plan_id"] for r in infra[:10]))
    if doc.get("run_problem"):
        body.append("Проблема запуску: " + explorer.sanitize(doc["run_problem"], 200))
    text = "\n".join(body)
    room = max_chars - len("\n".join(head)) - len(explorer.FENCE_CLOSE) - 40
    if len(text) > room:
        text = text[:max(room, 0)].rsplit("\n", 1)[0] + "\n… (скорочено)"
    return "\n".join(head) + "\n" + text + "\n" + explorer.FENCE_CLOSE
