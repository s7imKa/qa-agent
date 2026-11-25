"""Bug Validator: детерміноване повторне відтворення знайдених Assertion Engine помилок, щоб відсіяти вигадані та нестабільні баги.
Лише стандартна бібліотека, без LLM.

Для кожного результату `failed` (клас site) кейс виконується ще N разів у чистих контекстах браузера (`tools/asserter.js` у режимі
ASSERT_REPEAT, без повторів і без приховування падінь). Вердикт:
  confirmed       усі повтори впали тією ж перевіркою → справжній баг, потрапляє в bugs.json
  flaky           частина повторів пройшла → нестабільне, у «сумнівні»
  not_reproduced  усі повтори пройшли → хибне спрацювання, у «сумнівні»
  inconclusive    повтори завершились помилкою інфраструктури чи блокуванням: нічого не доведено, баг не вигадуємо й не відкидаємо
Результати попередніх запусків не змінюються: вердикти лежать у assertions/<run_id>/validation.json і bugs.json.
Кожен баг має стабільний `bug_id` (відбиток перевірки + сторінки), тож між запусками видно new / recurring.
"""
import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess

import asserter
import evidence
import explorer

SCHEMA_VERSION = 1
VERDICTS = ("confirmed", "flaky", "not_reproduced", "inconclusive")
VERIFY_MAP = {"confirmed": "reproduced", "flaky": "partial", "not_reproduced": "not_reproduced", "inconclusive": "blocked"}
SEVERITY = {"P0": "major", "P1": "minor", "P2": "trivial", "P3": "trivial"}
DEFAULTS = {"validator_reruns": 2, "validator_max_bugs": 10}


def _cfg(cfg, key):
    return cfg.get(key, DEFAULTS[key])


def failed_types(result):
    return sorted({a.get("type") for a in result.get("assertions") or [] if a.get("status") == "failed"})


def fingerprint(result, case):
    """Відбиток бага: перевірки, що впали, і місце (стан SPA чи сторінка). Не залежить від запуску, часу й тексту помилки."""
    place = ((case or {}).get("state") or {}).get("id") or result.get("page") or ""
    return hashlib.sha1(("|".join(failed_types(result)) + "@" + place + "#" + (result.get("category") or "")).encode("utf-8")).hexdigest()[:10]


def bug_id(fp):
    return "BUG-A" + fp[:6].upper()


def candidates(doc, plan, cfg):
    """Результати failed із класом site: лише їх має сенс відтворювати. error, blocked і skipped багами не є."""
    cases = {c["id"]: c for c in plan.get("cases", [])}
    out = [(r, cases.get(r["plan_id"])) for r in doc["results"] if r["status"] == "failed" and r.get("failure_class") == "site" and cases.get(r["plan_id"])]
    return out[:int(_cfg(cfg, "validator_max_bugs"))]


def classify(original, repeats):
    """Вердикт за повторами. original: результат, що впав; repeats: список {status, failed_types}."""
    want = set(failed_types(original))
    usable = [r for r in repeats if r.get("status") in ("passed", "failed")]
    if not usable:
        return "inconclusive"
    fails = [r for r in usable if r["status"] == "failed" and want & set(r.get("failed_types") or [])]
    passes = [r for r in usable if r["status"] == "passed"]
    if len(fails) == len(usable) == len(repeats):
        return "confirmed"
    if fails and passes:
        return "flaky"
    if len(passes) == len(usable) == len(repeats):
        return "not_reproduced"
    return "inconclusive"  # частина повторів зламалась інакше чи не виконалась: доказу ні за, ні проти


def history(proj_dir, current_run, fp):
    """Перший запуск, де цей відбиток уже був confirmed/flaky (для статусу new/recurring)."""
    base = os.path.join(proj_dir, asserter.DIR_NAME)
    try:
        runs = sorted(d for d in os.listdir(base) if asserter.RUN_RE.match(d) and d < current_run)
    except OSError:
        return None
    for run in runs:
        try:
            with open(os.path.join(base, run, "validation.json"), encoding="utf-8") as f:
                prev = json.load(f)
        except (OSError, ValueError):
            continue
        if any(b.get("fingerprint") == fp and b.get("verdict") in ("confirmed", "flaky") for b in prev.get("bugs", [])):
            return run
    return None


def _bug(doc, run_dir, r, case, verdict, repeats, fp, first_seen):
    pri = r.get("priority") or "P2"
    sev = SEVERITY.get(pri, "trivial")
    if r.get("confidence") == "low" and sev != "trivial":
        sev = "trivial" if sev == "minor" else "minor"  # низька впевніність (можливо застарілий локатор): серйозність на рівень нижче
    failed = [a for a in r.get("assertions") or [] if a.get("status") == "failed"]
    shot = r.get("screenshot")
    ev = ["assertions/%s/%s" % (doc["run_id"], shot)] if shot and os.path.isfile(os.path.join(run_dir, shot)) else []
    rid = evidence.result_id(doc["run_id"], r["plan_id"])
    return {
        "id": bug_id(fp), "title": explorer.sanitize("%s: %s" % (r.get("title"), failed[0].get("type") if failed else "помилка"), 140), "severity": sev,
        "area": r.get("category"), "url": r.get("url_actual") or "", "viewport": "1440x900", "preconditions": "; ".join((case or {}).get("preconditions") or []),
        "steps": evidence.repro_steps(case, r, doc.get("base_url", "")), "expected": "; ".join(e for e in r.get("expected") or []) or "див. кейс плану",
        "actual": r.get("actual") or r.get("failure_reason") or "", "evidence": ev, "console": r.get("console_errors") or [], "network": r.get("network_errors") or [],
        "how_found": "Assertion Engine, кейс %s; відтворено %d з %d повторів" % (r["plan_id"], sum(1 for x in repeats if x.get("status") == "failed"), len(repeats)),
        "flaky": verdict == "flaky", "source": "assertion_engine", "plan_id": r["plan_id"], "result_id": rid, "fingerprint": fp,
        "confidence": r.get("confidence") or "high", "status": "recurring" if first_seen else "new", "first_seen_run": first_seen or doc["run_id"],
        "verification": {"result": VERIFY_MAP[verdict], "attempts": len(repeats) + 1, "evidence": ev,
                         "observed": "; ".join("повтор %d: %s" % (x["attempt"], x["status"]) for x in repeats),
                         "notes": "Детерміноване повторне відтворення (без LLM): %s" % verdict},
    }


def validate_run(proj_dir, project, cfg, tests_dir, run_id=None, node="node", base_env=None, runner=subprocess.run, now=None):
    """Повторює кейси, що впали, і пише validation.json, bugs.json, bugs-summary.md у папку запуску. Повертає (документ, помилка)."""
    doc = asserter.load_latest(proj_dir) if not run_id else None
    if run_id:
        if not asserter.RUN_RE.match(run_id):
            return None, "некоректний run_id"
        try:
            with open(os.path.join(proj_dir, asserter.DIR_NAME, run_id, "results.json"), encoding="utf-8") as f:
                doc = json.load(f)
        except (OSError, ValueError):
            doc = None
    if not doc:
        return None, "немає результатів Assertion Engine (спершу запусти --assert)"
    run_dir = os.path.join(proj_dir, asserter.DIR_NAME, doc["run_id"])
    plan = None
    for name in ("test-plan.snapshot.json", None):
        path = os.path.join(run_dir, name) if name else os.path.join(proj_dir, "test-plan.json")
        try:
            with open(path, encoding="utf-8") as f:
                plan = json.load(f)
            break
        except (OSError, ValueError):
            continue
    if not plan:
        return None, "немає плану, за яким виконано запуск"
    if not explorer.host_allowed(cfg, project):
        return None, "хост %s не дозволений" % project.get("url")
    reruns = max(1, int(_cfg(cfg, "validator_reruns")))
    cands = candidates(doc, plan, cfg)
    vdir = os.path.join(run_dir, "validation")
    os.makedirs(vdir, exist_ok=True)
    node_doc, problem = None, ""
    if cands:
        files = {"cases": os.path.join(vdir, "cases.json"), "node_out": os.path.join(vdir, "repeats.node.json"), "shots": os.path.join(vdir, "screenshots"),
                 "logs": os.path.join(vdir, "logs"), "state": os.path.join(tests_dir, ".auth", "state.json") if os.path.exists(os.path.join(tests_dir, ".auth", "state.json")) else "",
                 "traces": os.path.join(vdir, "traces"), "axe": asserter.axe_path(tests_dir)}
        asserter._write(files["cases"], json.dumps([asserter.case_payload(c) for _r, c in cands], ensure_ascii=False, indent=1))
        env = asserter.build_env(base_env if base_env is not None else os.environ, project, cfg, files)
        env.update({"ASSERT_REPEAT": str(reruns), "ASSERT_RETRIES": "0"})
        timeout = int(float(asserter._cfg(cfg, "asserter_budget_min")) * 60) + 120
        try:
            r = runner([node, asserter.SCRIPT], cwd=tests_dir, env=env, capture_output=True, text=True, timeout=timeout)
            if r.returncode != 0:
                problem = "рушій завершився з кодом %s: %s" % (r.returncode, ((r.stderr or r.stdout or "")[-200:]).strip())
        except subprocess.TimeoutExpired:
            problem = "повтори не вклались у %d с" % timeout
        except OSError as ex:
            problem = "рушій не запустився: %s" % ex
        node_doc = asserter._read_json(files["node_out"])
    reported = {c.get("plan_id"): c for c in (node_doc or {}).get("cases", []) if isinstance(c, dict)}
    redact = asserter.make_redactor(project, cfg)
    entries, bugs, doubtful = [], [], []
    for r, case in cands:
        reps = (reported.get(r["plan_id"]) or {}).get("repeats") or []
        verdict = classify(r, reps) if reps else "inconclusive"
        fp = fingerprint(r, case)
        entry = {"bug_id": bug_id(fp), "fingerprint": fp, "plan_id": r["plan_id"], "result_id": evidence.result_id(doc["run_id"], r["plan_id"]), "verdict": verdict,
                 "original": {"status": r["status"], "failed_types": failed_types(r), "failure_reason": r.get("failure_reason")}, "repeats": reps,
                 "reruns": reruns, "note": problem if not reps else ""}
        if verdict in ("confirmed", "flaky", "not_reproduced"):
            b = _bug(doc, run_dir, r, case, verdict, reps, fp, history(proj_dir, doc["run_id"], fp))
            entry["status"] = b["status"]
            (bugs if verdict == "confirmed" else doubtful).append(b)
        entries.append(entry)
    counts = {v: sum(1 for e in entries if e["verdict"] == v) for v in VERDICTS}
    out = redact({"schema_version": SCHEMA_VERSION, "run_id": doc["run_id"], "created": (now or dt.datetime.now()).isoformat(timespec="seconds"), "reruns": reruns,
                  "candidates": len(cands), "counts": counts, "run_problem": problem, "bugs": entries})
    bugs_doc = redact({"schema_version": SCHEMA_VERSION, "run_id": doc["run_id"], "bugs": bugs, "doubtful_bugs": doubtful})
    asserter._write(os.path.join(run_dir, "validation.json"), json.dumps(out, ensure_ascii=False, indent=1) + "\n")
    asserter._write(os.path.join(run_dir, "bugs.json"), json.dumps(bugs_doc, ensure_ascii=False, indent=1) + "\n")
    asserter._write(os.path.join(run_dir, "bugs-summary.md"), summary_md(out, bugs_doc))
    try:  # доказ підтверджених багів: індекс оновлюємо, щоб він охопив і файли повторів
        evidence.collect(run_dir, doc, plan, redact)
    except Exception:  # noqa: BLE001
        pass
    return out, None


def summary_md(validation, bugs_doc):
    c = validation["counts"]
    L = ["# Валідація багів: запуск `%s`" % validation["run_id"], "",
         "Кандидатів (failed, клас site): **%d**; повторів на кандидата: %d." % (validation["candidates"], validation["reruns"]),
         "- підтверджено: %d" % c["confirmed"], "- нестабільні: %d" % c["flaky"], "- не відтворились (хибні спрацювання): %d" % c["not_reproduced"],
         "- нічого не доведено (інфраструктура чи блокування): %d" % c["inconclusive"], "", "## Підтверджені баги (%d)" % len(bugs_doc["bugs"])]
    for b in bugs_doc["bugs"]:
        L.append("- `%s` [%s] %s (`%s`, %s, перший запуск `%s`)" % (b["id"], b["severity"], b["title"], b["result_id"], b["status"], b["first_seen_run"]))
        L += ["  - очікувалось: %s" % b["expected"], "  - фактично: %s" % b["actual"]] + (["  - скріншот: `%s`" % b["evidence"][0]] if b["evidence"] else [])
    if not bugs_doc["bugs"]:
        L.append("- Немає.")
    L += ["", "## Сумнівні (%d)" % len(bugs_doc["doubtful_bugs"])]
    L += ["- `%s` %s: %s" % (b["id"], b["title"], b["verification"]["notes"]) for b in bugs_doc["doubtful_bugs"]] or ["- Немає."]
    if validation.get("run_problem"):
        L += ["", "## Проблема запуску", "- " + validation["run_problem"]]
    return "\n".join(L) + "\n"


def load_bugs(proj_dir, run_id=None):
    doc = None
    try:
        if run_id:
            path = os.path.join(proj_dir, asserter.DIR_NAME, run_id, "bugs.json")
        else:
            latest = asserter.load_latest(proj_dir) or {}
            path = os.path.join(proj_dir, asserter.DIR_NAME, latest.get("run_id", "-"), "bugs.json")
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return None
    return doc if isinstance(doc, dict) else None


def merge_into_report(report, bugs_doc, proj_dir, run_dir):
    """Додає підтверджені баги рушія в report['bugs'], сумнівні в report['doubtful_bugs']. Скріншоти копіюються в папку звіту.
    Баги вже мають verification (детерміноване відтворення), тож LLM-верифікатор їх повторно не перевіряє. Дублі за plan_id пропускаються."""
    if not bugs_doc:
        return {"added": 0, "doubtful": 0}
    have = {b.get("plan_id") for b in (report.get("bugs") or []) + (report.get("doubtful_bugs") or []) if b.get("plan_id")}
    added = doubtful = 0

    def adopt(b):
        b = dict(b)
        ev = []
        for rel in b.get("evidence") or []:
            src = os.path.join(proj_dir, rel)
            if os.path.isfile(src):
                dest_rel = "screenshots/%s.png" % b["id"]
                os.makedirs(os.path.join(run_dir, "screenshots"), exist_ok=True)
                shutil.copy(src, os.path.join(run_dir, dest_rel))
                ev.append(dest_rel)
        b["evidence"] = ev
        b["verification"] = dict(b.get("verification") or {}, evidence=ev)
        return b
    for b in bugs_doc.get("bugs") or []:
        if b.get("plan_id") not in have:
            report.setdefault("bugs", []).append(adopt(b))
            added += 1
    for b in bugs_doc.get("doubtful_bugs") or []:
        if b.get("plan_id") not in have:
            report.setdefault("doubtful_bugs", []).append(adopt(b))
            doubtful += 1
    return {"added": added, "doubtful": doubtful}


def prompt_block(validation, max_chars=2500):
    """Для Claude: які падіння рушія підтверджено повтором, а які відсіяно. Тексти санітизуються й ідуть у фенсі недовірених даних."""
    if not validation or not validation.get("candidates"):
        return ""
    c = validation["counts"]
    head = ["## Валідація багів рушія (Bug Validator)",
            "Падіння Assertion Engine повторено в чистих браузерах (%d повтори). Підтверджені (confirmed) уже внесені як баги з `source: assertion_engine`: "
            "не заводь їх вдруге. flaky і not_reproduced НЕ є багами: це хибні чи нестабільні спрацювання." % validation["reruns"], explorer.FENCE_OPEN]
    body = ["Кандидатів %d: confirmed %d, flaky %d, not_reproduced %d, inconclusive %d." % (validation["candidates"], c["confirmed"], c["flaky"], c["not_reproduced"], c["inconclusive"])]
    for b in validation["bugs"][:10]:
        body.append("- %s %s: %s" % (b["bug_id"], b["plan_id"], b["verdict"]))
    text = "\n".join(body)[:max_chars]
    return "\n".join(head) + "\n" + text + "\n" + explorer.FENCE_CLOSE
