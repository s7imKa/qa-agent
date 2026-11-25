"""Coverage Gate: контроль повноти тестування змін. Лише стандартна бібліотека.

Проблема: агент міг зупинитися на 12 кейсах при 28 змінених файлах і сам пропустити частину змін («не перевірено»). Тут повнота перестає
залежати від настрою агента:
  1. required_areas() групує змінені файли в ОБОВ'ЯЗКОВІ області (модуль, компонент, стилі) із мінімумом виконаних кейсів на кожну;
  2. evaluate() порівнює звіт агента з цим переліком: недопокриті області, пропущені й заблоковані кейси, загальна кількість;
  3. watcher запускає дотестування (до coverage_passes разів) ЛИШЕ для прогалин, а merge() зливає результат у report.json;
  4. у звіті лишається блок `coverage` (що було потрібно, скільки покрито, які прогалини лишились), тож «зелено» не вводить в оману.
Бюджет Cost Control і ліміт підписки діють і для дотестування.
"""
import os
import re

STYLE_EXT = (".scss", ".sass", ".css", ".less")
SKIP_SUFFIX = (".lock", ".md", ".txt", ".json", ".yml", ".yaml", ".map")
MIN_PER_AREA = 3
MAX_PER_AREA = 6


def area_key(path):
    """Назва області для файлу: модуль, компонент, стилі або тека."""
    parts = [p for p in str(path).replace("\\", "/").split("/") if p]
    if not parts:
        return "інше"
    name = parts[-1]
    if "modules" in parts:
        i = parts.index("modules")
        if i + 1 < len(parts) - 1:
            return "модуль %s" % parts[i + 1]
    if name.lower().endswith(STYLE_EXT):
        return "стилі (візуальна перевірка)"
    stem = re.sub(r"\.[A-Za-z0-9]+$", "", name)
    if "components" in parts or "pages" in parts or "views" in parts:
        return "%s %s" % (parts[-2] if len(parts) > 1 else "компонент", stem)
    return ("%s/%s" % (parts[-2], stem)) if len(parts) > 1 else stem


def required_areas(changes, cfg=None):
    """[{area, files, min_cases, commits}] за списком змінених файлів і комітів. Службові файли (lock, md, json, yml) областей не створюють."""
    files = []
    for d in (changes or {}).get("diffs") or []:
        p = d.get("new_path") or d.get("old_path") or ""
        if p and not p.lower().endswith(SKIP_SUFFIX) and not d.get("deleted_file"):
            files.append(p)
    groups = {}
    for f in files:
        groups.setdefault(area_key(f), []).append(f)
    commits = [(c.get("sha", "")[:8], c.get("title", "")) for c in (changes or {}).get("commits") or []]
    out = []
    for area, fs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
        stems = {re.sub(r"\.[A-Za-z0-9]+$", "", os.path.basename(f)).lower() for f in fs}
        related = [sha for sha, title in commits if any(s and s in title.lower() for s in stems) or area.split(" ", 1)[-1].lower() in title.lower()]
        mn = 2 if area.startswith("стилі") else min(MAX_PER_AREA, MIN_PER_AREA + len(fs) - 1)
        out.append({"area": area, "files": fs[:12], "min_cases": mn, "commits": related[:6]})
    return out


def coverage_block(areas, min_total):
    """Блок для промпту: що агент ЗОБОВ'ЯЗАНИЙ покрити, з мінімальною кількістю кейсів."""
    if not areas:
        return ""
    lines = ["## Обов'язкове покриття змін (Coverage Gate)",
             "Нижче області, зачеплені змінами. Для КОЖНОЇ потрібно мінімум вказану кількість ВИКОНАНИХ кейсів (pass чи fail, не skipped): позитивний сценарій, негативний, граничний, "
             "збереження/скасування, сусідня функція. Загалом не менше %d виконаних кейсів (pass чи fail) УЖЕ В ЦЬОМУ ПРОХОДІ: не завершуй роботу й не пиши report.json, поки не набереш цю кількість і не покриєш кожну область. Окремого дотестування не буде. Пропускати область не можна: бракує даних, дій чи доступу, тоді відкрий форму чи розділ, "
             "перевір усе, що можна без збереження, а решту винеси в `questions`. У кожному кейсі заповнюй `related_change` шляхом файлу зі списку. Після твого проходу "
             "система перевірить покриття й, за потреби, запустить дотестування прогалин." % min_total, ""]
    for a in areas:
        lines.append("- **%s**: мінімум %d кейсів. Файли: %s%s" % (a["area"], a["min_cases"], ", ".join(a["files"][:5]) + ("…" if len(a["files"]) > 5 else ""),
                                                                  (". Коміти: " + ", ".join(a["commits"])) if a["commits"] else ""))
    return "\n".join(lines)


def _hits(case, area):
    text = " ".join(str(case.get(k) or "") for k in ("title", "area", "related_change", "actual")) + " " + " ".join(str(x) for x in (case.get("code_refs") or []))
    text = text.lower()
    needles = {f.lower() for f in area["files"]} | {os.path.basename(f).lower() for f in area["files"]} | {re.sub(r"\.[A-Za-z0-9]+$", "", os.path.basename(f)).lower() for f in area["files"]}
    if area["area"].startswith("модуль "):
        needles.add(area["area"].split(" ", 1)[1].lower())
    return any(n and len(n) > 2 and n in text for n in needles)


def evaluate(report, areas, cfg=None):
    """Прогалини покриття. {ok, executed, min_total, gaps:[{kind, ...}], areas:[{area, need, have, covered}]}."""
    cfg = cfg or {}
    cases = report.get("test_cases") or []
    executed = [c for c in cases if c.get("status") in ("pass", "fail")]
    min_total = int(cfg.get("coverage_min_cases", 20))
    gaps, rows = [], []
    if areas and len(executed) < min_total:
        gaps.append({"kind": "count", "text": "виконано кейсів %d, потрібно щонайменше %d" % (len(executed), min_total)})
    mapped = (report.get("changes") or {}).get("mapped_areas") or []
    for a in areas:
        have = sum(1 for c in executed if _hits(c, a))
        flagged_untested = any(m.get("tested") is False and (set(m.get("files") or []) & set(a["files"]) or a["area"].split(" ", 1)[-1].lower() in str(m.get("area", "")).lower()) for m in mapped)
        covered = have >= a["min_cases"] and not flagged_untested
        rows.append({"area": a["area"], "need": a["min_cases"], "have": have, "covered": covered, "files": a["files"][:6]})
        if not covered:
            gaps.append({"kind": "area", "area": a["area"], "files": a["files"], "have": have, "need": a["min_cases"],
                         "text": "область «%s»: виконано %d з %d%s" % (a["area"], have, a["min_cases"], ", агент позначив її непротестованою" if flagged_untested else "")})
    for c in cases:
        if c.get("status") in ("skipped", "blocked"):
            gaps.append({"kind": "skipped", "id": c.get("id"), "title": c.get("title"), "text": "%s %s: %s" % (c.get("id"), c.get("status"), str(c.get("actual") or c.get("title"))[:160])})
    return {"ok": not gaps, "executed": len(executed), "min_total": min_total, "gaps": gaps, "areas": rows}


def _num(prefix, items, key="id"):
    n = 0
    for x in items or []:
        m = re.match(r"^%s-?(\d+)$" % prefix, str((x or {}).get(key) or ""))
        if m:
            n = max(n, int(m.group(1)))
    return n


def next_ids(report):
    return {"tc": _num("TC", report.get("test_cases")) + 1, "bug": _num("BUG", report.get("bugs")) + 1, "q": _num("Q", report.get("questions")) + 1}


def followup_text(gaps, existing_cases):
    g = "\n".join("- " + x["text"] for x in gaps[:40]) or "—"
    ex = "\n".join("- %s [%s] %s" % (c.get("id"), c.get("status"), str(c.get("title"))[:90]) for c in existing_cases[:80]) or "—"
    return g, ex


def merge(report, extra, n):
    """Зливає результат дотестування в report. Кейс із `replaces` оновлює пропущений; інші додаються. Повертає лічильники."""
    stats = {"cases_added": 0, "cases_updated": 0, "bugs_added": 0}
    cases = report.setdefault("test_cases", [])
    by_id = {c.get("id"): c for c in cases}
    nid = next_ids(report)
    for c in extra.get("test_cases") or []:
        if not isinstance(c, dict) or not c.get("title"):
            continue
        target = by_id.get(c.get("replaces"))
        c = {k: v for k, v in c.items() if k != "replaces"}
        if target is not None:
            target.update({k: v for k, v in c.items() if k != "id"})
            target["pass"] = n
            stats["cases_updated"] += 1
            continue
        if not c.get("id") or c["id"] in by_id:
            c["id"] = "TC-%03d" % nid["tc"]
            nid["tc"] += 1
        c["pass"] = n
        cases.append(c)
        by_id[c["id"]] = c
        stats["cases_added"] += 1
    bugs = report.setdefault("bugs", [])
    have = {b.get("id") for b in bugs}
    for b in extra.get("bugs") or []:
        if not isinstance(b, dict) or not b.get("title"):
            continue
        if not b.get("id") or b["id"] in have:
            b["id"] = "BUG-%03d" % nid["bug"]
            nid["bug"] += 1
        have.add(b["id"])
        bugs.append(b)
        stats["bugs_added"] += 1
    qs = report.setdefault("questions", [])
    seen = {str(q.get("question")).strip().lower() for q in qs}
    for q in extra.get("questions") or []:
        if isinstance(q, dict) and q.get("question") and str(q["question"]).strip().lower() not in seen:
            q = dict(q, id="Q-%d" % (_num("Q", qs) + 1))
            qs.append(q)
            seen.add(str(q["question"]).strip().lower())
    areas = ((report.setdefault("changes", {})).setdefault("mapped_areas", []))
    for u in extra.get("mapped_areas_update") or []:
        for m in areas:
            if isinstance(u, dict) and str(m.get("area")) == str(u.get("area")):
                m["tested"] = bool(u.get("tested", True))
    for key in ("knowledge_updates", "recommendations"):
        new_items = [x for x in (extra.get(key) or []) if x not in (report.get(key) or [])]
        if new_items:
            report.setdefault(key, []).extend(new_items)
    if extra.get("summary"):
        report["summary"] = "%s\n\nДотестування (прохід %d): %s" % (report.get("summary", ""), n, extra["summary"])
    return stats
