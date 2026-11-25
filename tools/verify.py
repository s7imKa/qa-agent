"""Незалежна перевірка багів: чиста логіка (промпт, розбір результату, злиття у звіт). Лише стандартна бібліотека.

Окремий агент «з чистого аркуша» повторює кроки з кожного бага в новому браузері. Він не бачить ні карти проєкту,
ні міркувань основного агента, тому підтверджує, що кроки справді працюють самі по собі.
"""
import json
import os

RESULTS = ("reproduced", "partial", "not_reproduced", "blocked")
# Поля, які бачить верифікатор. Міркування, підказки, консоль і докази основного агента навмисно не передаються.
BRIEF_FIELDS = ("id", "title", "url", "viewport", "preconditions", "steps", "expected", "actual")


def bug_brief(bug):
    return {k: bug.get(k) for k in BRIEF_FIELDS if bug.get(k)}


def build_prompt(template, project, login_block, bug, result_path, shots_dir):
    return template.format(project=project["name"], url=project["url"], login_block=login_block,
                           bug_json=json.dumps(bug_brief(bug), ensure_ascii=False, indent=2),
                           result_path=result_path, shots_dir=shots_dir, bug_id=bug.get("id", ""))


def parse_result(path, run_dir=None):
    """Читає result.json верифікатора. Будь-яка проблема з файлом = result 'error' (баг не вважаємо сумнівним:
    збій перевірки не доводить, що бага нема)."""
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {"result": "error", "notes": "Верифікатор не створив результат."}
    if not isinstance(d, dict) or d.get("result") not in RESULTS:
        return {"result": "error", "notes": "Верифікатор повернув некоректний результат."}
    ev = [str(p) for p in (d.get("evidence") or []) if p]
    if run_dir:  # шляхи робимо відносними до папки прогону, щоб звіт міг вбудувати зображення
        ev = [os.path.relpath(p if os.path.isabs(p) else os.path.join(os.path.dirname(path), p), run_dir) for p in ev]
    return {"result": d["result"], "attempts": d.get("attempts"), "observed": str(d.get("observed") or ""),
            "notes": str(d.get("notes") or ""), "evidence": ev}


def apply_results(report, results):
    """results: {bug_id: parse_result(...)}. not_reproduced переносить баг у report['doubtful_bugs'].
    Решта лишаються в report['bugs'] з полем verification. Повертає лічильники."""
    counts = {k: 0 for k in RESULTS + ("error",)}
    keep, doubtful = [], list(report.get("doubtful_bugs") or [])
    for b in report.get("bugs") or []:
        v = results.get(b.get("id"))
        if v is None:
            keep.append(b)
            continue
        counts[v["result"]] += 1
        b = dict(b, verification=v)
        (doubtful if v["result"] == "not_reproduced" else keep).append(b)
    report["bugs"] = keep
    if doubtful:
        report["doubtful_bugs"] = doubtful
    return counts


def summary(counts):
    parts = []
    for key, label in (("reproduced", "відтворено"), ("partial", "частково"), ("not_reproduced", "не відтворилось"),
                       ("blocked", "кроки неточні"), ("error", "перевірка не вдалась")):
        if counts.get(key):
            parts.append("%s: %d" % (label, counts[key]))
    return ", ".join(parts)
