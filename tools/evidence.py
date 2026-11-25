"""Evidence Collector: єдиний індекс доказів запуску Assertion Engine. Лише стандартна бібліотека.

Для кожного результату, що впав чи завершився помилкою, збирає «пакет доказів»: URL, заголовок, viewport, кроки відтворення,
фрагменти DOM цільових елементів, мережевий журнал (HAR-lite), журнал консолі, скріншот, опційно Playwright trace. Усе пов'язано
з `result_id = <run_id>:<plan_id>` і має `evidence_id` та SHA-256, тож доказ не можна підмінити непомітно.

Структура запуску:
  assertions/<run_id>/evidence.json                індекс
  assertions/<run_id>/evidence/<plan_id>.json      пакет доказів кейса
  assertions/<run_id>/screenshots|logs|traces/...  первинні файли (їх створює рушій)
"""
import datetime as dt
import hashlib
import json
import os

import explorer

SCHEMA_VERSION = 1
EVIDENCE_DIR = "evidence"


def result_id(run_id, plan_id):
    return "%s:%s" % (run_id, plan_id)


def evidence_id(rid, kind, n=0):
    return "EV-%s-%s%s" % (hashlib.sha1(rid.encode("utf-8")).hexdigest()[:8], kind, ("-%d" % n) if n else "")


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def repro_steps(case, result, base_url=""):
    """Кроки відтворення, зрозумілі людині без знання проєкту: кроки плану, шлях навігації SPA, очікуване й фактичне."""
    steps = []
    for s in (case or {}).get("steps") or []:
        steps.append(str(s).replace("{{BASE_URL}}", (base_url or "").rstrip("/")))
    st = (case or {}).get("state") or {}
    if st.get("nav_path") and not any("Перейти" in s for s in steps):
        steps.append("Перейти в розділ: " + " → ".join("«%s»" % n.get("text", "") for n in st["nav_path"]))
    for a in (result or {}).get("assertions") or []:
        if a.get("status") == "failed":
            steps.append("Перевірити %s: очікувалось %s, фактично %s" % (a.get("type"), json.dumps(a.get("expected"), ensure_ascii=False),
                                                                          json.dumps(a.get("actual"), ensure_ascii=False)))
    return [explorer.sanitize(s, 300) for s in steps]


def _file_entry(run_dir, rel, rid, plan_id, kind, n=0):
    path = os.path.join(run_dir, rel)
    if not rel or not os.path.isfile(path):
        return None
    return {"evidence_id": evidence_id(rid, kind, n), "result_id": rid, "plan_id": plan_id, "kind": kind, "path": rel, "sha256": sha256(path),
            "bytes": os.path.getsize(path), "created": dt.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec="seconds")}


def collect(run_dir, doc, plan, redact=lambda x: x):
    """Будує evidence.json і пакети доказів для результатів failed/error. Повертає індекс."""
    cases = {c["id"]: c for c in (plan or {}).get("cases", [])}
    items, packages = [], 0
    for r in doc["results"]:
        if r["status"] == "skipped":
            continue
        pid, rid = r["plan_id"], result_id(doc["run_id"], r["plan_id"])
        for kind, rel in (("screenshot", r.get("screenshot")), ("log", r.get("log")), ("trace", r.get("trace"))):
            e = _file_entry(run_dir, rel or "", rid, pid, kind)
            if e:
                items.append(e)
        if r["status"] not in ("failed", "error", "blocked"):
            continue
        last = {}
        log_path = os.path.join(run_dir, r.get("log") or "")
        try:
            with open(log_path, encoding="utf-8") as f:
                last = (json.load(f).get("attempts") or [{}])[-1].get("evidence") or {}
        except (OSError, ValueError):
            pass
        pack = redact({
            "evidence_id": evidence_id(rid, "package"), "result_id": rid, "plan_id": pid, "title": r.get("title"), "status": r["status"],
            "failure_class": r.get("failure_class"), "failure_reason": r.get("failure_reason"), "confidence": r.get("confidence"),
            "url": last.get("url") or r.get("url_actual"), "title_page": last.get("title"), "viewport": last.get("viewport"),
            "repro_steps": repro_steps(cases.get(pid), r, doc.get("base_url", "")), "expected": r.get("expected"), "actual": r.get("actual"),
            "assertions": [{k: a.get(k) for k in ("type", "status", "expected", "actual", "note", "target")} for a in r.get("assertions") or [] if a.get("status") != "passed"],
            "dom": last.get("dom") or [], "network_log": last.get("network_log") or [], "console_log": last.get("console_log") or [],
            "console_errors": r.get("console_errors") or [], "network_errors": r.get("network_errors") or [], "steps_completed": r.get("steps_completed") or [],
            "screenshot": r.get("screenshot"), "trace": r.get("trace"), "timestamp": r.get("finished") or r.get("started"),
        })
        rel = "%s/%s.json" % (EVIDENCE_DIR, pid)
        _write(os.path.join(run_dir, rel), json.dumps(pack, ensure_ascii=False, indent=1) + "\n")
        e = _file_entry(run_dir, rel, rid, pid, "package")
        if e:
            items.append(e)
            packages += 1
    index = {"schema_version": SCHEMA_VERSION, "run_id": doc["run_id"], "created": dt.datetime.now().isoformat(timespec="seconds"),
             "counts": {"items": len(items), "packages": packages}, "items": items}
    _write(os.path.join(run_dir, "evidence.json"), json.dumps(index, ensure_ascii=False, indent=1) + "\n")
    return index


def for_result(index, plan_id):
    return [e for e in (index or {}).get("items", []) if e["plan_id"] == plan_id]


def verify_integrity(run_dir, index):
    """Перевірка: усі файли з індексу існують і мають той самий SHA-256. Повертає список проблем."""
    bad = []
    for e in index.get("items", []):
        path = os.path.join(run_dir, e["path"])
        if not os.path.isfile(path):
            bad.append("%s: файл зник" % e["evidence_id"])
        elif sha256(path) != e["sha256"]:
            bad.append("%s: SHA-256 не збігається" % e["evidence_id"])
    return bad
