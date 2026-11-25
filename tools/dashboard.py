"""HTML Dashboard: один самодостатній файл із результатами QA-конвеєра. Лише стандартна бібліотека, без зовнішніх шрифтів, скриптів і мережі.

Збирає все, що конвеєр залишив у projects/<назва>/: карту сайту, план, запуски Assertion Engine (історія), підтверджені баги Bug Validator,
докази, міжбраузерні результати, звіти агента, регресію та журнал вартості (cost-ledger.jsonl). Результат:
  projects/<назва>/dashboard.html     сторінка проєкту (вкладки: огляд, баги, результати, покриття, якість, карта, вартість, історія)
  dashboard/index.html                зведення по всіх проєктах і вартість
Безпека: увесь текст із сайтів і звітів екранується (html.escape) на сервері, скрипт сторінки не вставляє дані в innerHTML. Скріншоти
підключаються відносними шляхами (сторінка лежить поруч із assertions/), тож папку проєкту можна відкрити з диска чи віддати як є.
"""
import datetime as dt
import html
import json
import math
import os

import cost

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATUSES = ("passed", "failed", "blocked", "skipped", "error")
STATUS_UA = {"passed": "пройдено", "failed": "впало", "blocked": "заблоковано", "skipped": "пропущено", "error": "помилка"}
PRIORITIES = ("P0", "P1", "P2", "P3")
SEV_ORDER = ("critical", "major", "minor", "trivial")
SEV_UA = {"critical": "критична", "major": "серйозна", "minor": "незначна", "trivial": "косметична"}
SEV_W = {"critical": 3.0, "major": 2.0, "minor": 1.0, "trivial": 0.25}
CAT_UA = {"smoke": "Smoke", "navigation": "Навігація", "auth": "Вхід", "forms": "Форми", "search": "Пошук", "filters": "Фільтри", "tables": "Таблиці",
          "edge_cases": "Крайні значення", "regression": "Регресія", "quality": "Якість сторінки", "responsive": "Адаптивність", "visual": "Верстка",
          "accessibility": "Доступність", "api": "API", "state": "Стан"}
PHASE_UA = {"explorer": "Site Explorer", "planner": "Test Planner", "asserter": "Assertion Engine", "validator": "Bug Validator", "regression": "Регресія",
            "claude": "Агент Claude", "verify": "Верифікація багів", "automate": "Автотести"}
E = html.escape


def esc(v, n=None):
    s = "" if v is None else str(v)
    return E(s[:n] if n else s, quote=True)


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, (dict, list)) else None
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- збір даних
def _runs(proj_dir, limit=30):
    base = os.path.join(proj_dir, "assertions")
    try:
        names = sorted(d for d in os.listdir(base) if d[:2] == "20" and os.path.isdir(os.path.join(base, d)))
    except OSError:
        return []
    out = []
    for n in names[-limit:]:
        doc = _load(os.path.join(base, n, "results.json"))
        if isinstance(doc, dict) and doc.get("counts"):
            out.append({"run_id": n, "started": doc.get("started"), "finished": doc.get("finished"), "counts": doc["counts"], "problem": doc.get("run_problem")})
    return out


def collect(proj_dir, project=None, ledger=None):
    name = os.path.basename(proj_dir.rstrip("/"))
    D = {"name": name, "url": (project or {}).get("url", ""), "generated": dt.datetime.now().isoformat(timespec="seconds")}
    D["map"] = _load(os.path.join(proj_dir, "site-map.json"))
    D["plan"] = _load(os.path.join(proj_dir, "test-plan.json"))
    D["runs"] = _runs(proj_dir)
    D["latest"] = D["bugs"] = D["validation"] = D["cross"] = D["evidence"] = None
    D["latest_run"] = D["runs"][-1]["run_id"] if D["runs"] else None
    if D["latest_run"]:
        rd = os.path.join(proj_dir, "assertions", D["latest_run"])
        D["latest"] = _load(os.path.join(rd, "results.json"))
        D["bugs"] = _load(os.path.join(rd, "bugs.json"))
        D["validation"] = _load(os.path.join(rd, "validation.json"))
        D["evidence"] = _load(os.path.join(rd, "evidence.json"))
        for r in reversed(D["runs"]):  # міжбраузерні результати можуть бути не в останньому запуску
            cb = _load(os.path.join(proj_dir, "assertions", r["run_id"], "crossbrowser.json"))
            if cb:
                D["cross"] = cb
                break
    reports = []
    base = os.path.join(proj_dir, "reports")
    try:
        dirs = sorted(d for d in os.listdir(base) if os.path.isdir(os.path.join(base, d)))[-10:]
    except OSError:
        dirs = []
    for d in dirs:
        r = _load(os.path.join(base, d, "report.json"))
        if isinstance(r, dict):
            sev = {}
            for b in r.get("bugs") or []:
                sev[b.get("severity")] = sev.get(b.get("severity"), 0) + 1
            tc = {}
            for t in r.get("test_cases") or []:
                tc[t.get("status")] = tc.get(t.get("status"), 0) + 1
            reports.append({"dir": d, "date": r.get("date"), "summary": r.get("summary"), "sev": sev, "tc": tc, "doubtful": len(r.get("doubtful_bugs") or []),
                            "bugs": [{"id": b.get("id"), "title": b.get("title"), "severity": b.get("severity"), "source": b.get("source") or "agent",
                                      "verification": (b.get("verification") or {}).get("result")} for b in (r.get("bugs") or [])][:30],
                            "regression": r.get("regression"), "has_html": os.path.exists(os.path.join(base, d, "report.html"))})
    D["reports"] = reports
    D["manifest"] = _load(os.path.join(proj_dir, "tests", "manifest.json"))
    D["cost_rows"] = [r for r in (ledger if ledger is not None else cost.load()) if r.get("project") == name]
    return D


def health(D):
    """Індекс здоров'я 0..100. 55% частка пройдених серед виконаних, 25% відсутність серйозних багів, 20% повнота виконання плану."""
    doc = D.get("latest")
    if not doc:
        return None
    c = doc["counts"]["by_status"]
    executed = c["passed"] + c["failed"] + c["blocked"] + c["error"]
    if not executed:
        return None
    pass_rate = c["passed"] / executed
    weight = sum(SEV_W.get(b.get("severity"), 0.25) for b in ((D.get("bugs") or {}).get("bugs") or []))
    if D.get("reports"):
        weight += sum(SEV_W.get(k, 0.25) * v for k, v in D["reports"][-1]["sev"].items())
    plan_auto = sum(1 for r in doc["results"] if r["status"] != "skipped") or 1
    runnable = sum(1 for r in doc["results"] if r.get("skip_reason") not in ("destructive", "manual_review", "needs_human_review", "no_assertions")) or 1
    coverage = min(1.0, executed / runnable)
    score = round(100 * (0.55 * pass_rate + 0.25 * (1 - min(1.0, weight / 6.0)) + 0.20 * coverage))
    return {"score": score, "pass_rate": round(pass_rate * 100), "coverage": round(coverage * 100), "weight": round(weight, 2), "executed": executed, "plan_auto": plan_auto}


def level(score):
    return "ok" if score is None or score >= 85 else "warn" if score >= 60 else "fail"


# ---------------------------------------------------------------- SVG та компоненти
def donut(parts, size=190, center="", sub=""):
    total = sum(v for _l, v, _c in parts) or 1
    r, sw = size / 2 - 16, 20
    c = 2 * math.pi * r
    cx = cy = size / 2
    segs, off = [], 0.0
    for _label, v, cls in parts:
        if v <= 0:
            continue
        ln = v / total * c
        segs.append('<circle class="seg %s" cx="%.1f" cy="%.1f" r="%.1f" stroke-dasharray="%.2f %.2f" stroke-dashoffset="%.2f"><title>%s: %s</title></circle>' % (
            cls, cx, cy, r, max(ln - 2, 0.5), c - ln + 2, -off, esc(_label), v))
        off += ln
    return ('<svg class="donut" viewBox="0 0 %d %d" width="%d" height="%d" role="img"><circle class="track" cx="%.1f" cy="%.1f" r="%.1f" stroke-width="%d"/>'
            '<g transform="rotate(-90 %.1f %.1f)" stroke-width="%d">%s</g><text x="50%%" y="47%%" class="dc" text-anchor="middle">%s</text>'
            '<text x="50%%" y="60%%" class="ds" text-anchor="middle">%s</text></svg>') % (size, size, size, size, cx, cy, r, sw, cx, cy, sw, "".join(segs), esc(center), esc(sub))


def ring(score, size=132, label="здоров'я"):
    r, sw = size / 2 - 10, 11
    c = 2 * math.pi * r
    pct = (score or 0) / 100
    lv = level(score)
    return ('<svg class="ring %s" viewBox="0 0 %d %d" width="%d" height="%d" role="img" aria-label="Індекс здоров\'я %s"><circle class="rtrack" cx="%d" cy="%d" r="%.1f" stroke-width="%d"/>'
            '<circle class="rval" cx="%d" cy="%d" r="%.1f" stroke-width="%d" stroke-dasharray="%.2f %.2f" transform="rotate(-90 %d %d)"/>'
            '<text x="50%%" y="52%%" class="rt" text-anchor="middle">%s</text><text x="50%%" y="68%%" class="rs" text-anchor="middle">%s</text></svg>') % (
        lv, size, size, size, size, "–" if score is None else score, size / 2, size / 2, r, sw, size / 2, size / 2, r, sw, pct * c, c, size / 2, size / 2, "–" if score is None else score, esc(label))


def line_chart(series, labels, w=620, h=190, ymax=None, fmt=lambda v: str(v)):
    """series: [(назва, [значення], css)]. Площа під першою серією."""
    pad_l, pad_r, pad_t, pad_b = 52, 14, 12, 26
    n = max((len(s[1]) for s in series), default=0)
    if n == 0:
        return '<div class="empty">Даних поки немає</div>'
    top = ymax or max((max(s[1]) if s[1] else 0 for s in series), default=1) or 1
    iw, ih = w - pad_l - pad_r, h - pad_t - pad_b
    px = lambda i: pad_l + (iw * i / (n - 1) if n > 1 else iw / 2)  # noqa: E731
    py = lambda v: pad_t + ih - ih * (v / top)  # noqa: E731
    tick = lambda k: (int(top * k / 4) if float(top * k / 4).is_integer() else round(top * k / 4, 1))  # noqa: E731
    grid = "".join('<line class="gl" x1="%d" x2="%d" y1="%.1f" y2="%.1f"/><text class="ax" x="%d" y="%.1f" text-anchor="end">%s</text>' % (
        pad_l, w - pad_r, py(top * k / 4), py(top * k / 4), pad_l - 6, py(top * k / 4) + 4, esc(fmt(tick(k)))) for k in range(5))
    body = ""
    for idx, (name, vals, cls) in enumerate(series):
        pts = " ".join("%.1f,%.1f" % (px(i), py(v)) for i, v in enumerate(vals))
        if idx == 0 and len(vals) > 1:
            body += '<polygon class="area %s" points="%.1f,%.1f %s %.1f,%.1f"/>' % (cls, px(0), py(0), pts, px(len(vals) - 1), py(0))
        body += '<polyline class="ln %s" fill="none" points="%s"/>' % (cls, pts)
        body += "".join('<circle class="dot %s" cx="%.1f" cy="%.1f" r="3.4"><title>%s: %s</title></circle>' % (cls, px(i), py(v), esc(name), esc(fmt(v))) for i, v in enumerate(vals))
    xl = "".join('<text class="ax" x="%.1f" y="%d" text-anchor="middle">%s</text>' % (px(i), h - 8, esc(l)) for i, l in enumerate(labels) if n <= 8 or i % math.ceil(n / 8) == 0 or i == n - 1)
    return '<svg class="line" viewBox="0 0 %d %d" width="100%%" role="img">%s%s%s</svg>' % (w, h, grid, body, xl)


def legend(items):
    return '<div class="legend">%s</div>' % "".join('<span><i class="sw %s"></i>%s <b>%s</b></span>' % (cls, esc(label), esc(val)) for label, val, cls in items)


def stacked_rows(rows, order=STATUSES):
    """rows: [(мітка, {статус: n})] → смуги, що складаються з кольорових сегментів."""
    mx = max((sum(d.values()) for _l, d in rows), default=0) or 1
    out = []
    for label, d in rows:
        tot = sum(d.values())
        segs = "".join('<span class="seg-%s" style="width:%.2f%%" title="%s: %d"></span>' % (s, d.get(s, 0) / mx * 100, STATUS_UA[s], d.get(s, 0)) for s in order if d.get(s))
        out.append('<div class="srow"><span class="sl">%s</span><div class="sbar">%s</div><span class="sv">%d</span></div>' % (esc(label), segs, tot))
    return "".join(out) or '<div class="empty">Даних поки немає</div>'


def hbars(rows, cls="accent"):
    mx = max((v for _l, v in rows), default=0) or 1
    out = ['<div class="hrow"><span class="sl">%s</span><div class="sbar"><span class="fill %s" style="width:%.1f%%"></span></div><span class="sv">%s</span></div>' % (esc(l), cls, v / mx * 100, v) for l, v in rows]
    return "".join(out) or '<div class="empty">Даних поки немає</div>'


def meter(label, pct, detail="", warn=80):
    pct = max(0, min(100, pct or 0))
    cls = "fail" if pct >= 100 or pct >= 90 else "warn" if pct >= warn else "ok"
    return '<div class="meter"><div class="mh"><span>%s</span><b>%s%%</b></div><div class="mbar"><span class="fill %s" style="width:%s%%"></span></div><div class="md">%s</div></div>' % (esc(label), "%.0f" % pct, cls, "%.1f" % pct, esc(detail))


def kpi(label, value, sub="", cls="", trend=None, icon="", inverse=False):
    t = ""
    if trend is not None and trend != 0:  # inverse: зростання погане (впало, заблоковано)
        good = (trend > 0) != inverse
        t = '<span class="trend %s">%s %s</span>' % ("up" if good else "down", "▲" if trend > 0 else "▼", abs(trend))
    return '<div class="kpi %s"><div class="kl">%s%s</div><div class="kv">%s%s</div><div class="ks">%s</div></div>' % (cls, ('<i class="ic">%s</i>' % icon) if icon else "", esc(label), esc(value), t, esc(sub))


def badge(text, cls):
    return '<span class="badge b-%s">%s</span>' % (cls, esc(text))


def status_badge(s):
    return badge(STATUS_UA.get(s, s), s)


def thumb(rel):
    if not rel:
        return ""
    return '<a class="thumb" href="%s" data-lb><img loading="lazy" alt="скріншот" src="%s"></a>' % (esc(rel), esc(rel))


def when(ts):
    if not ts:
        return "—"
    try:
        return dt.datetime.fromisoformat(str(ts)).strftime("%d.%m.%Y %H:%M")
    except ValueError:
        return esc(ts)


def dur(sec):
    sec = int(sec or 0)
    return "%d хв %02d с" % (sec // 60, sec % 60) if sec >= 60 else "%d с" % sec


def card(title, body, cls="", sub=""):
    return '<section class="card %s"><header><h3>%s</h3>%s</header>%s</section>' % (cls, esc(title), ('<span class="sub">%s</span>' % esc(sub)) if sub else "", body)


# ---------------------------------------------------------------- вкладки проєкту
def _run_labels(runs):
    """Підписи осі: час, якщо всі запуски одного дня, інакше день і місяць."""
    ids = [r["run_id"] for r in runs]
    if len({i[:10] for i in ids}) == 1:
        return ["%s:%s" % (i[11:13], i[13:15]) for i in ids]
    return ["%s.%s" % (i[8:10], i[5:7]) for i in ids]


def tab_overview(D, H):
    doc = D["latest"]
    parts = []
    if not doc:
        return card("Поки немає результатів", '<div class="empty">Запусти <code>python3 tools/watcher.py --assert %s</code>, і тут з\'являться статистика й графіки.</div>' % esc(D["name"]))
    c = doc["counts"]
    st = c["by_status"]
    donut_html = donut([(STATUS_UA[s], st[s], "c-" + s) for s in STATUSES], center=str(c["total"]), sub="кейсів") + legend([(STATUS_UA[s], st[s], "sw-" + s) for s in STATUSES])
    prio = stacked_rows([(p, c["by_priority"].get(p, {})) for p in PRIORITIES])
    runs = D["runs"][-14:]
    trend = line_chart([("Відсоток пройдених", [round(r["counts"]["by_status"]["passed"] / max(1, sum(r["counts"]["by_status"][k] for k in ("passed", "failed", "blocked", "error"))) * 100) for r in runs], "l-ok"),
                        ("Впало", [r["counts"]["by_status"]["failed"] for r in runs], "l-fail")], _run_labels(runs), ymax=100, fmt=lambda v: "%s" % v)
    cats = {}
    for r in doc["results"]:
        d = cats.setdefault(r.get("category") or "?", {})
        d[r["status"]] = d.get(r["status"], 0) + 1
    cat_rows = stacked_rows([(CAT_UA.get(k, k), v) for k, v in sorted(cats.items(), key=lambda kv: -sum(kv[1].values()))])
    top = [r for r in doc["results"] if r["status"] == "failed"][:6]
    issues = "".join('<li>%s <b>%s</b><span class="m">%s · %s</span></li>' % (badge(r.get("priority"), "p" + str(r.get("priority"))[1:]), esc(r.get("title"), 90), esc(r.get("page"), 40), esc(r.get("failure_reason"), 90)) for r in top)
    parts.append('<div class="grid g3">%s%s%s</div>' % (card("Статуси кейсів", donut_html, "center"), card("За пріоритетами", prio), card("За категоріями", cat_rows)))
    parts.append('<div class="grid g2">%s%s</div>' % (card("Динаміка запусків", trend + legend([("Відсоток пройдених", "%", "sw-passed"), ("Впало", "шт", "sw-failed")]), "", "останні %d" % len(runs)),
                                                      card("Потребують уваги", ('<ul class="issues">%s</ul>' % issues) if issues else '<div class="ok-box">Невдалих кейсів немає ✔</div>')))
    return "".join(parts)


def tab_bugs(D):
    out = []
    bugs = (D.get("bugs") or {}).get("bugs") or []
    dbl = (D.get("bugs") or {}).get("doubtful_bugs") or []
    val = D.get("validation") or {}
    head = ""
    if val:
        c = val["counts"]
        head = legend([("Підтверджено", c["confirmed"], "sw-failed"), ("Нестабільні", c["flaky"], "sw-blocked"), ("Не відтворились", c["not_reproduced"], "sw-skipped"), ("Нічого не доведено", c["inconclusive"], "sw-error")])
        head += '<p class="note">Кожне падіння повторено %s разів у чистих браузерах (Bug Validator): лише <b>підтверджені</b> є багами, решта це хибні чи нестабільні спрацювання.</p>' % esc(val.get("reruns"))
    cards = []
    for b in bugs:
        ev = "".join(thumb(p) for p in (b.get("evidence") or [])[:1])
        steps = "".join("<li>%s</li>" % esc(s, 220) for s in (b.get("steps") or [])[:8])
        cards.append('<article class="bug sev-%s"><header>%s<h4>%s</h4><span class="id">%s · %s</span></header><div class="cols"><div><p><b>Очікувалось.</b> %s</p><p><b>Фактично.</b> %s</p>'
                     '<details><summary>Кроки відтворення</summary><ol>%s</ol></details></div><div>%s</div></div><footer>%s</footer></article>' % (
                         esc(b.get("severity")), badge(SEV_UA.get(b.get("severity"), b.get("severity")), "sev-" + str(b.get("severity"))), esc(b.get("title"), 140), esc(b.get("id")),
                         esc(b.get("result_id")), esc(b.get("expected"), 260), esc(b.get("actual"), 260), steps, ev,
                         "%s %s" % (badge("підтверджено", "passed"), esc("новий" if b.get("status") == "new" else "повторюється з %s" % b.get("first_seen_run")))))
    out.append(card("Підтверджені баги рушія (%d)" % len(bugs), head + ("".join(cards) or '<div class="ok-box">Підтверджених багів немає ✔</div>')))
    if dbl:
        rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (esc(b.get("id")), esc(b.get("title"), 110), esc((b.get("verification") or {}).get("notes"), 100)) for b in dbl)
        out.append(card("Сумнівні (%d)" % len(dbl), '<table class="t"><thead><tr><th>ID</th><th>Опис</th><th>Вердикт</th></tr></thead><tbody>%s</tbody></table>' % rows, "", "не вважаються багами"))
    rep = D["reports"][-1] if D.get("reports") else None
    if rep:
        rows = "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (esc(b["id"]), badge(SEV_UA.get(b["severity"], b["severity"]), "sev-" + str(b["severity"])), esc(b["title"], 120),
                                                                                esc(b["verification"] or ("рушій" if b["source"] == "assertion_engine" else "—"))) for b in rep["bugs"])
        link = '<a class="lnk" href="reports/%s/report.html">відкрити звіт</a>' % esc(rep["dir"]) if rep["has_html"] else ""
        out.append(card("Звіт агента: %s" % esc(rep["dir"]), '<p class="note">%s</p>%s%s' % (esc(rep["summary"], 500), ('<table class="t"><thead><tr><th>ID</th><th>Важливість</th><th>Опис</th><th>Перевірка</th></tr></thead><tbody>%s</tbody></table>' % rows) if rows else '<div class="ok-box">Агент багів не знайшов ✔</div>', link)))
    return "".join(out)


def tab_results(D):
    doc = D.get("latest")
    if not doc:
        return card("Результати", '<div class="empty">Запусків ще не було</div>')
    order = {"failed": 0, "error": 1, "blocked": 2, "passed": 3, "skipped": 4}
    rs = sorted(doc["results"], key=lambda r: (order.get(r["status"], 9), PRIORITIES.index(r["priority"]) if r.get("priority") in PRIORITIES else 9))
    chips = '<div class="chips" id="chips"><button class="chip on" data-f="all">Усі <b>%d</b></button>%s</div>' % (len(rs), "".join(
        '<button class="chip c-%s" data-f="%s">%s <b>%d</b></button>' % (s, s, STATUS_UA[s], doc["counts"]["by_status"][s]) for s in STATUSES))
    rows = []
    for r in rs[:400]:
        det = []
        if r.get("failure_reason"):
            det.append("<p><b>Причина:</b> %s%s</p>" % (esc(r["failure_reason"], 400), (" · клас: %s" % esc(r.get("failure_class"))) if r.get("failure_class") else ""))
        if r.get("expected"):
            det.append("<p><b>Очікувалось:</b> %s</p>" % esc("; ".join(r["expected"]), 400))
        if r.get("actual"):
            det.append("<p><b>Фактично:</b> %s</p>" % esc(r["actual"], 400))
        bad = [a for a in r.get("assertions") or [] if a.get("status") != "passed"]
        if bad:
            det.append("<ul class='asr'>%s</ul>" % "".join("<li><code>%s</code> %s %s</li>" % (esc(a.get("type")), status_badge(a.get("status")), esc(json.dumps(a.get("actual"), ensure_ascii=False) if a.get("actual") is not None else a.get("note"), 200)) for a in bad[:6]))
        if r.get("console_errors"):
            det.append("<p><b>Консоль:</b> %s</p>" % esc(" | ".join(r["console_errors"][:3]), 300))
        if r.get("network_errors"):
            det.append("<p><b>Мережа:</b> %s</p>" % esc(" | ".join(r["network_errors"][:3]), 300))
        if r.get("steps_completed"):
            det.append("<details class='inner'><summary>Виконані кроки (%d)</summary><ol>%s</ol></details>" % (len(r["steps_completed"]), "".join("<li>%s</li>" % esc(s, 160) for s in r["steps_completed"][:20])))
        if r.get("screenshot"):
            det.append(thumb("assertions/%s/%s" % (D["latest_run"], r["screenshot"])))
        rows.append('<tr data-status="%s" data-q="%s"><td>%s</td><td>%s</td><td><details><summary>%s</summary><div class="det">%s</div></details></td><td class="m">%s</td><td class="m">%s</td><td class="m r">%s</td></tr>' % (
            esc(r["status"]), esc((str(r.get("title")) + " " + str(r.get("page")) + " " + str(r.get("plan_id"))).lower(), 200), status_badge(r["status"]), badge(r.get("priority"), "p" + str(r.get("priority"))[1:]),
            esc(r.get("title"), 110), "".join(det) or '<p class="m">Без додаткових деталей</p>', esc(CAT_UA.get(r.get("category"), r.get("category")), 30), esc(r.get("page"), 40), esc(("%.1f с" % (r["duration_ms"] / 1000)) if r.get("duration_ms") else "—")))
    table = '<input id="q" class="search" type="search" placeholder="Пошук за назвою, сторінкою чи plan_id…" aria-label="Пошук"><div class="tw"><table class="t" id="rt"><thead><tr><th>Статус</th><th>Пріоритет</th><th>Кейс</th><th>Категорія</th><th>Сторінка</th><th>Час</th></tr></thead><tbody>%s</tbody></table></div>' % "".join(rows)
    return card("Результати останнього запуску", chips + table, "", doc["run_id"])


def tab_coverage(D):
    plan = D.get("plan")
    if not plan:
        return card("Покриття", '<div class="empty">Плану ще немає: <code>--plan %s</code></div>' % esc(D["name"]))
    c = plan["counts"]
    cats = hbars([(CAT_UA.get(k, k), v) for k, v in sorted(c["by_category"].items(), key=lambda kv: -kv[1])])
    prio = hbars([(p, c["by_priority"].get(p, 0)) for p in PRIORITIES], "accent2")
    mix = legend([("Автоматичні", c["total"] - c["manual_review"], "sw-passed"), ("Ручні (manual_review)", c["manual_review"], "sw-blocked"), ("Очікування невідоме", c["needs_human_review"], "sw-error"),
                  ("Дублів відкинуто", c["deduplicated"], "sw-skipped")])
    nt = "".join("<li><code>%s</code> %s</li>" % (esc(x["path"], 60), esc(x["reason"], 120)) for x in plan["pages_without_tests"][:20]) or "<li class='ok'>Усі сторінки мають кейси ✔</li>"
    lim = "".join("<li>%s</li>" % esc(x, 300) for x in plan["limitations"])
    manual = [x for x in plan["cases"] if x["execution_mode"] == "manual_review"][:15]
    man = "".join("<li>%s <b>%s</b><span class='m'>%s</span></li>" % (badge(x["priority"], "p" + x["priority"][1:]), esc(x["title"], 90), esc((x["review_reasons"] or [""])[0], 110)) for x in manual) or "<li class='ok'>Немає</li>"
    return ('<div class="grid g3">%s%s%s</div><div class="grid g2">%s%s</div>%s' % (
        card("Кейсів за категоріями (%d)" % c["total"], cats), card("За пріоритетами", prio), card("Склад плану", mix + '<p class="note">План від %s, карта сайту: %s сторінок.</p>' % (esc(when(plan.get("generated"))), esc(plan["site_map"]["pages"]))),
        card("Сторінки без тестів", "<ul class='plain'>%s</ul>" % nt), card("Потребують людини", "<ul class='issues'>%s</ul>" % man),
        card("Обмеження й невідомі очікування", "<ul class='plain'>%s</ul>" % (lim or "<li class='ok'>Немає</li>"))))


def tab_quality(D):
    doc = D.get("latest")
    if not doc:
        return card("Якість", '<div class="empty">Запусків ще не було</div>')
    out = []
    groups = (("accessibility", "Доступність (axe-core)", "WCAG 2.x A/AA"), ("responsive", "Адаптивність", "планшет і телефон"), ("visual", "Візуальні перевірки", "евристики"),
              ("api", "API-запити сторінок", "контракт відповідей"), ("state", "Стан", "сесія й сценарії"), ("quality", "Якість сторінки", "lang, title, H1, переповнення"))
    for key, title, sub in groups:
        rs = [r for r in doc["results"] if r.get("category") == key]
        if not rs:
            continue
        cnt = {s: sum(1 for r in rs if r["status"] == s) for s in STATUSES}
        rows = []
        for r in rs[:40]:
            bad = [a for a in r.get("assertions") or [] if a.get("status") != "passed"]
            what = "; ".join(("%s: %s" % (a.get("type"), json.dumps(a.get("actual"), ensure_ascii=False))) if a.get("actual") is not None else str(a.get("note")) for a in bad[:2]) or r.get("failure_reason") or ""
            rows.append("<tr><td>%s</td><td>%s</td><td class='m'>%s</td><td class='m'>%s</td></tr>" % (status_badge(r["status"]), esc(r.get("title"), 90), esc(r.get("page"), 36), esc(what, 150)))
        out.append(card(title, legend([(STATUS_UA[s], cnt[s], "sw-" + s) for s in STATUSES if cnt[s]]) + '<div class="tw"><table class="t"><tbody>%s</tbody></table></div>' % "".join(rows), "", sub))
    cb = D.get("cross")
    if cb:
        cols = [cb["primary"]] + [b["browser"] for b in cb["browsers"] if b["available"]]
        miss = [b for b in cb["browsers"] if not b["available"]]
        head = "".join("<th>%s</th>" % esc(c) for c in cols)
        rows = "".join("<tr><td>%s</td>%s</tr>" % (esc(r["title"], 80), "".join("<td>%s</td>" % status_badge(r["statuses"].get(c, "skipped")) for c in cols)) for r in cb["rows"][:30])
        note = "".join('<p class="note warn">%s не встановлено: <code>%s</code></p>' % (esc(b["browser"]), esc(b["hint"])) for b in miss)
        cc = cb["counts"]
        out.append(card("Міжбраузерна матриця", legend([("однаково", cc["same"], "sw-passed"), ("специфічні для браузера", cc["browser_specific"], "sw-failed"), ("нічого не доведено", cc["inconclusive"], "sw-error")]) + note +
                        ('<div class="tw"><table class="t"><thead><tr><th>Кейс</th>%s</tr></thead><tbody>%s</tbody></table></div>' % (head, rows)), "", "запуск " + str(cb["run_id"])))
    return "".join(out) or card("Якість", '<div class="empty">Кейсів якості в останньому запуску немає</div>')


def tab_map(D):
    m = D.get("map")
    if not m:
        return card("Карта сайту", '<div class="empty">Карти ще немає: Site Explorer не запускався</div>')
    pages = m["pages"]
    kinds = {}
    for p in pages:
        kinds[p.get("kind") or "?"] = kinds.get(p.get("kind") or "?", 0) + 1
    states = [p for p in pages if p.get("state_id") and p.get("state_kind") != "initial"]
    st = {s: sum(1 for p in states if p.get("state_kind") == s) for s in ("module", "tab", "modal")}
    info = legend([("Сторінок", len(pages), "sw-accent"), ("Станів SPA", len(states), "sw-accent2"), ("Форм", sum(len(p.get("forms") or []) for p in pages), "sw-passed"),
                   ("Таблиць", sum(len(p.get("tables") or []) for p in pages), "sw-blocked")])
    meta = '<p class="note">Обхід: %s (%s), вхід: %s, зібрано %s.</p>' % ("повний" if m.get("complete") else "неповний", esc(m.get("stop_reason")), esc({True: "так", False: "ні", "expired": "сесія застаріла"}.get(m.get("authenticated"), "?")), esc(when(m.get("generated"))))
    rows = "".join("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td class='m'>%s</td><td class='m'>%s</td></tr>" % (esc(p["path"], 70), badge(p.get("kind") or "?", "kind"), esc(p.get("title"), 60), "%s ф · %s т · %s кн" % (len(p.get("forms") or []), len(p.get("tables") or []), len(p.get("buttons") or []) ), esc(p.get("status"))) for p in pages[:120])
    post = "".join("<tr><td><code>%s</code></td><td>%s</td><td>%s</td></tr>" % (esc(a["endpoint"], 70), esc(a["count"]), esc("%s: %s" % (a["hint"], a["why"]), 110)) for a in (m.get("post_analysis") or [])[:12])
    spa = next((p.get("spa") for p in pages if p.get("spa")), None) or {}
    hid = "".join("<li>%s</li>" % esc(x.get("text")) for x in (spa.get("hidden_nav") or [])[:12])
    skip = "".join("<li>%s <span class='m'>%s</span></li>" % (esc(x.get("text")), esc(x.get("reason"))) for x in (spa.get("skipped_nav") or [])[:15])
    out = [card("Огляд карти", info + meta), '<div class="grid g2">%s%s</div>' % (card("Типи сторінок", hbars(sorted(kinds.items(), key=lambda kv: -kv[1]), "accent2")),
                                                                                  card("Шаблони URL", hbars([(t["pattern"], t["count"]) for t in (m.get("templates") or [])[:8]]) if m.get("templates") else '<div class="empty">Однотипних сторінок немає</div>'))]
    if states:
        out.append(card("Стани SPA", legend([("модулі", st["module"], "sw-accent"), ("вкладки", st["tab"], "sw-accent2"), ("модальні вікна", st["modal"], "sw-blocked")]) +
                        '<div class="grid g2"><div><h4>Меню, що не натискалось</h4><ul class="plain">%s</ul></div><div><h4>Пропущено політикою безпеки</h4><ul class="plain">%s</ul></div></div>' % (hid or "<li>—</li>", skip or "<li>—</li>")))
    if post:
        out.append(card("Заблоковані не-GET запити", '<p class="note">Дозволяє лише allowlist проєкту. Підказка нижче це здогад за назвою, а не дозвіл.</p><table class="t"><thead><tr><th>Ендпоінт</th><th>Разів</th><th>Підказка</th></tr></thead><tbody>%s</tbody></table>' % post))
    out.append(card("Сторінки та стани (%d)" % len(pages), '<div class="tw"><table class="t"><thead><tr><th>Шлях</th><th>Тип</th><th>Заголовок</th><th>Вміст</th><th>Код</th></tr></thead><tbody>%s</tbody></table></div>' % rows))
    return "".join(out)


def tab_cost(D, cfg, usage_state):
    rows = D.get("cost_rows") or []
    s = cost.summarize(rows)
    t = s["totals"]
    avg = round(t["minutes"] / t["runs"], 1) if t["runs"] else 0
    k = '<div class="kpis">%s%s%s%s</div>' % (kpi("Прогонів", t["runs"], "у журналі вартості", icon="▶"), kpi("Час", "%s хв" % t["minutes"], "у середньому %s хв" % avg, icon="⏱"),
                                               kpi("Токенів", cost.fmt_tokens(t["tokens"]), "вхід+вихід+запис кешу", icon="◈"), kpi("Орієнтовно", ("$%.2f" % t["usd"]) if t["usd_known"] else "—", "за cost_prices" if t["usd_known"] else "додай cost_prices у конфіг", icon="$"))
    days = s["days"][-14:]
    mins = line_chart([("Хвилини", [d["minutes"] for d in days], "l-accent"), ], [d["date"][5:].replace("-", ".") for d in days], fmt=lambda v: "%s хв" % v) if days else '<div class="empty">Журнал порожній: дані з\'являться після наступного прогону</div>'
    tok = line_chart([("Токени", [d["tokens"] for d in days], "l-accent2")], [d["date"][5:].replace("-", ".") for d in days], fmt=cost.fmt_tokens) if days else ""
    ph = s["phases"]
    phase_donut = donut([(PHASE_UA.get(k_, k_), v, "c-ph%d" % (i % 6)) for i, (k_, v) in enumerate(ph.items())], center="%s хв" % round(sum(ph.values()) / 60, 1), sub="за фазами") + \
        legend([(PHASE_UA.get(k_, k_), dur(v), "sw-ph%d" % (i % 6)) for i, (k_, v) in enumerate(ph.items())]) if ph else '<div class="empty">Тривалість фаз ще не збиралась</div>'
    bs = cost.budget_status(cfg or {}, cost.load())
    meters = "".join(meter(i["name"], i["pct"], "%s з %s %s" % (i["used"], i["limit"], i["unit"]), float((cfg or {}).get("cost_warn_percent", 80))) for i in bs["items"]) or \
        '<div class="empty">Бюджетів не задано. Додай у config.json: <code>cost_budget_daily_runs</code>, <code>cost_budget_daily_minutes</code>, <code>cost_budget_daily_tokens</code>, <code>cost_budget_weekly_tokens</code>.</div>'
    lim = ""
    for name_, label in (("five_hour", "Вікно 5 годин"), ("seven_day", "Вікно тижня")):
        w = ((usage_state or {}).get("windows") or {}).get(name_)
        if w and w.get("pct") is not None:
            lim += meter("Ліміт підписки: " + label, w["pct"], "скид: %s" % (dt.datetime.fromtimestamp(w["resets_at"]).strftime("%d.%m %H:%M") if w.get("resets_at") else "—"))
    last = "".join("<tr><td>%s</td><td class='m'>%s</td><td>%s хв</td><td>%s</td><td>%s</td><td class='m'>%s</td></tr>" % (
        esc(when(r.get("ts"))), esc(r.get("kind", "")), esc(r.get("minutes")), esc(cost.fmt_tokens(cost.total_tokens(r.get("tokens"))) if r.get("tokens") else "н/д"),
        esc(("~%s%%" % r["usage_delta"].get("five_hour")) if (r.get("usage_delta") or {}).get("five_hour") is not None else "—"), esc(", ".join("%s %s" % (PHASE_UA.get(a, a), dur(b)) for a, b in sorted((r.get("phases") or {}).items(), key=lambda kv: -kv[1])[:3]))) for r in reversed(rows[-12:]))
    out = [k, '<div class="grid g2">%s%s</div>' % (card("Час за днями", mins), card("Токени за днями", tok or '<div class="empty">Токени невідомі</div>')),
           '<div class="grid g2">%s%s</div>' % (card("Де йде час", phase_donut, "center"), card("Бюджети й ліміти", '<div class="meters">%s%s</div>' % (meters, lim), "", {"ok": "у межах", "warn": "наближаєшся до межі", "stop": "бюджет вичерпано"}[bs["level"]]))]
    if last:
        out.append(card("Останні прогони", '<div class="tw"><table class="t"><thead><tr><th>Коли</th><th>Тип</th><th>Час</th><th>Токени</th><th>Ліміт 5 год</th><th>Найдовші фази</th></tr></thead><tbody>%s</tbody></table></div>' % last))
    if t["runs"] and not any(r.get("tokens") for r in rows):
        out.append('<p class="note warn">Токени не визначено: транскрипти Claude Code (~/.claude/projects) недоступні. Час і ліміт підписки враховано.</p>')
    return "".join(out)


def tab_history(D):
    runs = list(reversed(D["runs"]))
    rows = "".join("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td><a class='lnk' href='assertions/%s/summary.md'>summary</a></td></tr>" % (
        esc(r["run_id"]), esc(r["counts"]["total"]), *[esc(r["counts"]["by_status"][s]) for s in ("passed", "failed", "blocked", "skipped", "error")], esc(r["run_id"])) for r in runs[:30])
    rep = "".join("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>" % (esc(r["dir"]), esc(r["date"]), esc(sum(r["sev"].values())), esc(", ".join("%s %d" % (SEV_UA.get(k, k), v) for k, v in r["sev"].items()) or "—"),
                                                                                                  ("<a class='lnk' href='reports/%s/report.html'>звіт</a>" % esc(r["dir"])) if r["has_html"] else "") for r in reversed(D["reports"]))
    man = D.get("manifest") or {}
    specs = man.get("specs") or {}
    reg = ""
    if specs:
        stc = {}
        for v in specs.values():
            stc[v.get("last_status")] = stc.get(v.get("last_status"), 0) + 1
        reg = card("Регресійні автотести", legend([("Усього", len(specs), "sw-accent")] + [(str(k), v, "sw-passed" if k == "passed" else "sw-failed") for k, v in stc.items()]))
    return ((card("Запуски Assertion Engine", '<div class="tw"><table class="t"><thead><tr><th>Запуск</th><th>Всього</th><th>Пройдено</th><th>Впало</th><th>Заблок.</th><th>Пропущено</th><th>Помилок</th><th></th></tr></thead><tbody>%s</tbody></table></div>' % rows) if rows else card("Запуски Assertion Engine", '<div class="empty">Запусків ще не було</div>'))
            + (card("Звіти агента", '<div class="tw"><table class="t"><thead><tr><th>Прогін</th><th>Дата</th><th>Багів</th><th>За важливістю</th><th></th></tr></thead><tbody>%s</tbody></table></div>' % rep) if rep else "") + reg)


# ---------------------------------------------------------------- CSS і JS
CSS = """
:root{--bg:#0b1020;--bg2:#0e1530;--card:#121a31;--card2:#18213d;--line:#27325a;--text:#e8edf9;--muted:#93a0c2;--accent:#818cf8;--accent2:#22d3ee;--ok:#34d399;--fail:#f87171;--warn:#fbbf24;--skip:#94a3b8;--err:#c084fc;
--shadow:0 12px 34px rgba(0,0,0,.38);--r:16px;color-scheme:dark}
[data-theme=light]{--bg:#f3f5fb;--bg2:#e9edf8;--card:#fff;--card2:#f6f8fd;--line:#e1e6f2;--text:#1a2342;--muted:#64708f;--accent:#4f5df0;--accent2:#0891b2;--ok:#059669;--fail:#dc2626;--warn:#d97706;--skip:#64748b;--err:#9333ea;--shadow:0 10px 28px rgba(31,42,95,.09);color-scheme:light}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:radial-gradient(1200px 500px at 10% -10%,color-mix(in srgb,var(--accent) 16%,transparent),transparent),radial-gradient(900px 480px at 100% 0,color-mix(in srgb,var(--accent2) 12%,transparent),transparent),var(--bg);color:var(--text);font:15px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,Helvetica,Arial,sans-serif;min-height:100vh}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}code{font:12.5px ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--card2);padding:1px 6px;border-radius:6px;border:1px solid var(--line)}
.wrap{max-width:1280px;margin:0 auto;padding:0 22px 60px}
.top{position:sticky;top:0;z-index:20;backdrop-filter:blur(14px);background:color-mix(in srgb,var(--bg) 78%,transparent);border-bottom:1px solid var(--line)}
.top .in{max-width:1280px;margin:0 auto;padding:12px 22px;display:flex;align-items:center;gap:16px;flex-wrap:wrap}
.logo{font-weight:800;letter-spacing:.2px;display:flex;align-items:center;gap:10px}.logo i{width:26px;height:26px;border-radius:8px;background:linear-gradient(135deg,var(--accent),var(--accent2));display:inline-block;box-shadow:0 4px 14px color-mix(in srgb,var(--accent) 50%,transparent)}
.tabs{display:flex;gap:4px;flex-wrap:wrap;flex:1}.tab{border:0;background:transparent;color:var(--muted);padding:8px 14px;border-radius:999px;font-weight:600;font-size:13.5px;font-family:inherit;cursor:pointer;transition:.15s}.tab:hover{color:var(--text);background:var(--card)}.tab.on{background:var(--accent);color:#fff;box-shadow:0 6px 16px color-mix(in srgb,var(--accent) 40%,transparent)}
.tools{display:flex;gap:8px}.btn{border:1px solid var(--line);background:var(--card);color:var(--text);padding:7px 12px;border-radius:10px;cursor:pointer;font-weight:600;font-size:13px;font-family:inherit}.btn:hover{border-color:var(--accent)}
.hero{display:grid;grid-template-columns:auto 1fr;gap:26px;align-items:center;margin:26px 0 18px;padding:26px 28px;border-radius:22px;background:linear-gradient(135deg,color-mix(in srgb,var(--accent) 22%,var(--card)),var(--card) 55%);border:1px solid var(--line);box-shadow:var(--shadow)}
.hero h1{margin:0 0 4px;font-size:30px;letter-spacing:-.4px}.hero .u{color:var(--muted);word-break:break-all}.hero .meta{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}
.ring .rtrack{fill:none;stroke:var(--line)}.ring .rval{fill:none;stroke-linecap:round;transition:stroke-dasharray .8s}.ring.ok .rval{stroke:var(--ok)}.ring.warn .rval{stroke:var(--warn)}.ring.fail .rval{stroke:var(--fail)}.ring .rt{font-weight:800;font-size:34px;font-family:inherit;fill:var(--text)}.ring .rs{font-size:12px;font-family:inherit;fill:var(--muted)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:14px;margin-bottom:18px}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:16px 18px;box-shadow:var(--shadow);position:relative;overflow:hidden}.kpi:before{content:"";position:absolute;inset:0 0 auto 0;height:3px;background:linear-gradient(90deg,var(--accent),var(--accent2))}
.kpi.ok:before{background:var(--ok)}.kpi.fail:before{background:var(--fail)}.kpi.warn:before{background:var(--warn)}
.kl{color:var(--muted);font-size:12.5px;text-transform:uppercase;letter-spacing:.6px;font-weight:700;display:flex;align-items:center;gap:6px}.ic{font-style:normal;opacity:.8}.kv{font-size:32px;font-weight:800;letter-spacing:-.5px;margin-top:4px}.ks{color:var(--muted);font-size:13px}
.trend{font-size:12px;font-weight:700;margin-left:8px;padding:2px 7px;border-radius:999px;vertical-align:middle}.trend.up{background:color-mix(in srgb,var(--ok) 20%,transparent);color:var(--ok)}.trend.down{background:color-mix(in srgb,var(--fail) 20%,transparent);color:var(--fail)}
.grid{display:grid;gap:16px;margin-bottom:16px}.g2{grid-template-columns:repeat(auto-fit,minmax(420px,1fr))}.g3{grid-template-columns:repeat(auto-fit,minmax(310px,1fr))}
.card{background:var(--card);border:1px solid var(--line);border-radius:var(--r);padding:18px 20px;box-shadow:var(--shadow);margin-bottom:16px}.grid .card{margin-bottom:0}.card header{display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin-bottom:12px}
.card h3{margin:0;font-size:15.5px}.card h4{margin:6px 0;font-size:13.5px;color:var(--muted)}.sub{color:var(--muted);font-size:12.5px}.center{text-align:center}.center .legend{justify-content:center}
.legend{display:flex;flex-wrap:wrap;gap:6px 16px;margin:10px 0;font-size:13px;color:var(--muted)}.legend b{color:var(--text)}.sw{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px}
.sw-passed,.c-passed,.seg-passed,.fill.ok{background:var(--ok)}.sw-failed,.seg-failed,.fill.fail{background:var(--fail)}.sw-blocked,.seg-blocked,.fill.warn{background:var(--warn)}.sw-skipped,.seg-skipped{background:var(--skip)}.sw-error,.seg-error{background:var(--err)}.sw-accent,.fill.accent{background:var(--accent)}.sw-accent2,.fill.accent2{background:var(--accent2)}
.donut .track{fill:none;stroke:var(--line)}.donut .seg{fill:none;stroke-linecap:butt}.c-passed.seg{stroke:var(--ok)}.c-failed.seg{stroke:var(--fail)}.c-blocked.seg{stroke:var(--warn)}.c-skipped.seg{stroke:var(--skip)}.c-error.seg{stroke:var(--err)}
.c-ph0.seg{stroke:#818cf8}.c-ph1.seg{stroke:#22d3ee}.c-ph2.seg{stroke:#34d399}.c-ph3.seg{stroke:#fbbf24}.c-ph4.seg{stroke:#f472b6}.c-ph5.seg{stroke:#c084fc}.sw-ph0{background:#818cf8}.sw-ph1{background:#22d3ee}.sw-ph2{background:#34d399}.sw-ph3{background:#fbbf24}.sw-ph4{background:#f472b6}.sw-ph5{background:#c084fc}
.donut .dc{font-weight:800;font-size:30px;font-family:inherit;fill:var(--text)}.donut .ds{font-size:12px;font-family:inherit;fill:var(--muted)}
.srow,.hrow{display:grid;grid-template-columns:120px 1fr 36px;gap:10px;align-items:center;margin:8px 0;font-size:13px}.sl{color:var(--muted);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.sv{text-align:right;font-weight:700}
.sbar{height:12px;background:var(--card2);border-radius:99px;display:flex;overflow:hidden;border:1px solid var(--line)}.sbar span{display:block;height:100%}.fill{display:block;height:100%;border-radius:99px}
.line .gl{stroke:var(--line);stroke-dasharray:3 4}.line .ax{fill:var(--muted);font-size:11px;font-family:inherit}.line .ln{stroke-width:2.4;stroke-linejoin:round}.line .l-ok{stroke:var(--ok);fill:var(--ok)}.line .l-fail{stroke:var(--fail);fill:var(--fail)}.line .l-accent{stroke:var(--accent);fill:var(--accent)}.line .l-accent2{stroke:var(--accent2);fill:var(--accent2)}.line polyline.ln{fill:none}.line .area{opacity:.12;stroke:none}.line .dot{stroke:var(--card);stroke-width:2}
.badge{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:700;border:1px solid transparent;white-space:nowrap}
.b-passed{background:color-mix(in srgb,var(--ok) 18%,transparent);color:var(--ok)}.b-failed{background:color-mix(in srgb,var(--fail) 18%,transparent);color:var(--fail)}.b-blocked{background:color-mix(in srgb,var(--warn) 20%,transparent);color:var(--warn)}.b-skipped{background:color-mix(in srgb,var(--skip) 20%,transparent);color:var(--skip)}.b-error{background:color-mix(in srgb,var(--err) 20%,transparent);color:var(--err)}
.b-p0{background:var(--fail);color:#fff}.b-p1{background:var(--warn);color:#1b1500}.b-p2{background:color-mix(in srgb,var(--accent) 25%,transparent);color:var(--accent)}.b-p3{background:var(--card2);color:var(--muted);border-color:var(--line)}
.b-sev-critical{background:var(--fail);color:#fff}.b-sev-major{background:color-mix(in srgb,var(--fail) 28%,transparent);color:var(--fail)}.b-sev-minor{background:color-mix(in srgb,var(--warn) 25%,transparent);color:var(--warn)}.b-sev-trivial{background:var(--card2);color:var(--muted);border-color:var(--line)}.b-kind{background:var(--card2);color:var(--accent2);border-color:var(--line)}
.chips{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}.chip{border:1px solid var(--line);background:var(--card2);color:var(--text);border-radius:999px;padding:6px 14px;cursor:pointer;font-weight:600;font-size:13px;font-family:inherit}.chip.on{border-color:var(--accent);background:color-mix(in srgb,var(--accent) 20%,transparent)}.chip b{margin-left:4px;color:var(--muted)}
.search{width:100%;padding:11px 14px;border-radius:12px;border:1px solid var(--line);background:var(--card2);color:var(--text);font-size:14px;font-family:inherit;margin-bottom:12px}.search:focus{outline:2px solid var(--accent);outline-offset:1px}
.tw{overflow:auto;border-radius:12px;border:1px solid var(--line)}.t{width:100%;border-collapse:collapse;font-size:13.5px}.t th{position:sticky;top:0;background:var(--card2);text-align:left;color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.5px;padding:10px 12px}.t td{padding:10px 12px;border-top:1px solid var(--line);vertical-align:top}.t tbody tr:hover{background:color-mix(in srgb,var(--accent) 6%,transparent)}.m{color:var(--muted);font-size:12.5px}.r{text-align:right;white-space:nowrap}
details>summary{cursor:pointer;font-weight:600;list-style:none}details>summary::-webkit-details-marker{display:none}details>summary:before{content:"▸";display:inline-block;margin-right:7px;color:var(--accent);transition:.15s}details[open]>summary:before{transform:rotate(90deg)}.det{margin:10px 0 4px;padding:12px 14px;border-radius:12px;background:var(--card2);border:1px solid var(--line);font-size:13px}.det p{margin:5px 0}.asr{margin:6px 0;padding-left:18px}.inner{margin-top:6px}
.bug{border:1px solid var(--line);border-left:5px solid var(--fail);border-radius:14px;padding:14px 16px;margin:12px 0;background:var(--card2)}.bug.sev-minor{border-left-color:var(--warn)}.bug.sev-trivial{border-left-color:var(--skip)}.bug header{display:flex;gap:10px;align-items:center;flex-wrap:wrap}.bug h4{margin:0;font-size:15px;color:var(--text);flex:1}.bug .id{color:var(--muted);font:12px ui-monospace,Menlo,monospace}.bug .cols{display:grid;grid-template-columns:1fr auto;gap:18px}.bug footer{margin-top:8px}
.thumb{display:inline-block;margin:6px 6px 0 0;border-radius:10px;overflow:hidden;border:1px solid var(--line)}.thumb img{display:block;max-width:240px;max-height:150px;object-fit:cover}
.issues,.plain{list-style:none;margin:0;padding:0}.issues li{padding:9px 0;border-top:1px solid var(--line);display:flex;gap:8px;flex-wrap:wrap;align-items:center}.issues li:first-child{border-top:0}.issues .m{flex-basis:100%}.plain li{padding:6px 0;border-top:1px solid var(--line);font-size:13.5px}.plain li:first-child{border-top:0}.ok{color:var(--ok)}
.ok-box{padding:16px;border-radius:12px;background:color-mix(in srgb,var(--ok) 12%,transparent);color:var(--ok);font-weight:700;text-align:center}.empty{padding:22px;text-align:center;color:var(--muted);border:1px dashed var(--line);border-radius:12px}.note{color:var(--muted);font-size:13px}.note.warn{color:var(--warn)}
.meters{display:grid;gap:14px}.meter .mh{display:flex;justify-content:space-between;font-size:13.5px}.mbar{height:10px;background:var(--card2);border:1px solid var(--line);border-radius:99px;overflow:hidden;margin:6px 0}.md{color:var(--muted);font-size:12.5px}
.projects{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:18px;margin:26px 0}.pc{background:var(--card);border:1px solid var(--line);border-radius:20px;padding:22px;box-shadow:var(--shadow);display:grid;grid-template-columns:auto 1fr;gap:18px;align-items:center;transition:.2s}.pc:hover{transform:translateY(-3px);border-color:var(--accent)}.pc h2{margin:0 0 2px;font-size:20px}.pc .stats{display:flex;gap:14px;flex-wrap:wrap;margin-top:10px;font-size:13px;color:var(--muted)}.pc .stats b{color:var(--text)}
.lb{position:fixed;inset:0;background:rgba(5,8,20,.88);display:none;align-items:center;justify-content:center;z-index:50;cursor:zoom-out}.lb.on{display:flex}.lb img{max-width:92vw;max-height:90vh;border-radius:12px;box-shadow:0 20px 60px rgba(0,0,0,.6)}
footer.pg{color:var(--muted);font-size:12.5px;text-align:center;margin-top:30px}.lnk{font-weight:600}
@media(max-width:760px){.hero{grid-template-columns:1fr}.g2{grid-template-columns:1fr}.bug .cols{grid-template-columns:1fr}.srow,.hrow{grid-template-columns:90px 1fr 30px}}
@media print{.top,.tools,.chips,.search{display:none!important}body{background:#fff;color:#000}.card,.kpi,.hero{box-shadow:none}.tabpane{display:block!important;page-break-inside:avoid}}
"""

JS = """
(function(){
var root=document.documentElement,saved=null;try{saved=localStorage.getItem('qa-theme')}catch(e){}
root.setAttribute('data-theme',saved||(window.matchMedia&&matchMedia('(prefers-color-scheme: light)').matches?'light':'dark'));
var tb=document.getElementById('theme');if(tb)tb.onclick=function(){var n=root.getAttribute('data-theme')==='dark'?'light':'dark';root.setAttribute('data-theme',n);try{localStorage.setItem('qa-theme',n)}catch(e){}};
var tabs=[].slice.call(document.querySelectorAll('.tab')),panes=[].slice.call(document.querySelectorAll('.tabpane'));
function show(id){if(!panes.length)return;var ok=false;panes.forEach(function(p){var on=p.id==='t-'+id;p.hidden=!on;ok=ok||on});if(!ok){id=panes[0].id.slice(2);panes[0].hidden=false}
tabs.forEach(function(t){t.classList.toggle('on',t.dataset.t===id)});}
tabs.forEach(function(t){t.onclick=function(){location.hash=t.dataset.t;show(t.dataset.t)}});
show((location.hash||'').slice(1)||(tabs[0]&&tabs[0].dataset.t));window.addEventListener('hashchange',function(){show((location.hash||'').slice(1))});
var rows=[].slice.call(document.querySelectorAll('#rt tbody tr')),f='all',q='';
function apply(){rows.forEach(function(r){var ok=(f==='all'||r.dataset.status===f)&&(!q||r.dataset.q.indexOf(q)>-1);r.hidden=!ok})}
[].forEach.call(document.querySelectorAll('#chips .chip'),function(c){c.onclick=function(){f=c.dataset.f;[].forEach.call(document.querySelectorAll('#chips .chip'),function(x){x.classList.toggle('on',x===c)});apply()}});
var s=document.getElementById('q');if(s)s.oninput=function(){q=s.value.toLowerCase();apply()};
var lb=document.createElement('div');lb.className='lb';lb.innerHTML='<img alt="">';document.body.appendChild(lb);lb.onclick=function(){lb.classList.remove('on')};
document.addEventListener('click',function(e){var a=e.target.closest&&e.target.closest('[data-lb]');if(a){e.preventDefault();lb.firstChild.src=a.href;lb.classList.add('on')}});
document.addEventListener('keydown',function(e){if(e.key==='Escape')lb.classList.remove('on')});
})();
"""


# ---------------------------------------------------------------- сторінки
def _page(title, body, tabs_html=""):
    return ('<!doctype html><html lang="uk"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>%s</title>'
            '<style>%s</style></head><body>%s<script>%s</script></body></html>') % (esc(title), CSS, body, JS)


def render_project(D, cfg=None, usage_state=None):
    H = health(D)
    doc = D.get("latest")
    c = doc["counts"] if doc else None
    prev = D["runs"][-2]["counts"]["by_status"] if len(D["runs"]) > 1 else None
    st = c["by_status"] if c else {s: 0 for s in STATUSES}
    delta = lambda key: (st[key] - prev[key]) if prev else None  # noqa: E731
    m = D.get("map") or {}
    pages = m.get("pages") or []
    plan = D.get("plan")
    bugs = (D.get("bugs") or {}).get("bugs") or []
    cases = plan["counts"]["total"] if plan else 0
    executed = (H or {}).get("executed", 0)
    last_min = None
    if doc and doc.get("started") and doc.get("finished"):
        try:
            last_min = int((dt.datetime.fromisoformat(doc["finished"]) - dt.datetime.fromisoformat(doc["started"])).total_seconds())
        except ValueError:
            pass
    kpis = '<div class="kpis">%s</div>' % "".join([
        kpi("Сторінок у карті", len(pages), ("станів SPA: %d" % sum(1 for p in pages if p.get("state_id") and p.get("state_kind") != "initial")) if pages else "карти ще немає", icon="◎"),
        kpi("Кейсів у плані", cases, ("автоматичних: %d" % (cases - plan["counts"]["manual_review"])) if plan else "плану ще немає", icon="☰"),
        kpi("Виконано", executed, "без пропущених", icon="▶"),
        kpi("Пройдено", "%s%%" % H["pass_rate"] if H else "—", "%d з %d" % (st["passed"], executed) if H else "", "ok" if H and H["pass_rate"] >= 90 else "warn" if H else "", delta("passed"), "✔"),
        kpi("Впало", st["failed"], "кейсів зі статусом failed", "fail" if st["failed"] else "ok", delta("failed"), "✖", True),
        kpi("Підтверджені баги", len(bugs), "Bug Validator", "fail" if bugs else "ok", None, "⚑"),
        kpi("Заблоковано", st["blocked"], "за політикою безпеки чи умовами", "warn" if st["blocked"] else "", delta("blocked"), "⛔", True),
        kpi("Тривалість запуску", dur(last_min) if last_min is not None else "—", "останній прогін рушія", icon="⏱")])
    meta = "".join([badge("запуск " + (D["latest_run"] or "—"), "kind"), badge("вхід: " + ("так" if m.get("authenticated") is True else "ні" if m.get("authenticated") is False else "сесія застаріла" if m.get("authenticated") else "—"), "kind"),
                    badge("карта: " + ("повна" if m.get("complete") else "неповна" if m else "—"), "kind"), badge("оновлено " + when(D["generated"]), "kind")])
    hero = '<div class="hero">%s<div><h1>%s</h1><div class="u">%s</div><div class="meta">%s</div></div></div>' % (ring(H["score"] if H else None), esc(D["name"]), esc(D["url"]), meta)
    panes = (("overview", "Огляд", tab_overview(D, H)), ("bugs", "Баги", tab_bugs(D)), ("results", "Результати", tab_results(D)), ("coverage", "Покриття", tab_coverage(D)),
             ("quality", "Якість", tab_quality(D)), ("map", "Карта сайту", tab_map(D)), ("cost", "Вартість", tab_cost(D, cfg, usage_state)), ("history", "Історія", tab_history(D)))
    top = '<div class="top"><div class="in"><div class="logo"><i></i>QA Dashboard</div><nav class="tabs">%s</nav><div class="tools"><a class="btn" href="../../dashboard/index.html">Усі проєкти</a><button class="btn" id="theme" type="button">Тема</button><button class="btn" onclick="print()" type="button">Друк</button></div></div></div>' % "".join(
        '<button class="tab" data-t="%s" type="button">%s</button>' % (k, esc(t)) for k, t, _b in panes)
    body = top + '<div class="wrap">' + hero + kpis + "".join('<div class="tabpane" id="t-%s">%s</div>' % (k, b) for k, _t, b in panes) + \
        '<footer class="pg">Згенеровано %s · індекс здоров\'я: 55%% частка пройдених, 25%% відсутність серйозних багів, 20%% повнота виконання плану</footer></div>' % esc(when(D["generated"]))
    return _page("QA Dashboard: %s" % D["name"], body)


def render_index(items, cfg=None, usage_state=None, ledger=None):
    ledger = ledger if ledger is not None else cost.load()
    s = cost.summarize(ledger)
    t = s["totals"]
    cards = []
    for D in items:
        H = health(D)
        c = D["latest"]["counts"]["by_status"] if D.get("latest") else None
        mini = donut([(STATUS_UA[x], c[x], "c-" + x) for x in STATUSES], size=110, center=str(sum(c.values())), sub="кейсів") if c else ring(None, 110)
        bugs = len((D.get("bugs") or {}).get("bugs") or [])
        cards.append('<a class="pc" href="../projects/%s/dashboard.html">%s<div><h2>%s</h2><div class="m">%s</div><div class="stats"><span>здоров\'я <b>%s</b></span><span>багів <b>%d</b></span><span>сторінок <b>%d</b></span>%s</div></div></a>' % (
            esc(D["name"]), ring(H["score"], 110) if H else mini, esc(D["name"]), esc(D["url"]), esc(H["score"] if H else "—"), bugs, len((D.get("map") or {}).get("pages") or []),
            ("<span>впало <b>%d</b></span>" % c["failed"]) if c else ""))
    k = '<div class="kpis">%s</div>' % "".join([kpi("Проєктів", len(items), icon="▤"), kpi("Прогонів", t["runs"], "у журналі вартості", icon="▶"), kpi("Часу", "%s хв" % t["minutes"], icon="⏱"), kpi("Токенів", cost.fmt_tokens(t["tokens"]), icon="◈")])
    bs = cost.budget_status(cfg or {}, ledger)
    meters = "".join(meter(i["name"], i["pct"], "%s з %s %s" % (i["used"], i["limit"], i["unit"])) for i in bs["items"])
    for name_, label in (("five_hour", "5 годин"), ("seven_day", "тиждень")):
        w = ((usage_state or {}).get("windows") or {}).get(name_)
        if w and w.get("pct") is not None:
            meters += meter("Ліміт підписки: " + label, w["pct"], "скид: %s" % (dt.datetime.fromtimestamp(w["resets_at"]).strftime("%d.%m %H:%M") if w.get("resets_at") else "—"))
    days = s["days"][-14:]
    chart = line_chart([("Хвилини", [d["minutes"] for d in days], "l-accent")], [d["date"][5:].replace("-", ".") for d in days], fmt=lambda v: "%s хв" % v) if days else '<div class="empty">Журнал вартості порожній</div>'
    body = ('<div class="top"><div class="in"><div class="logo"><i></i>QA Dashboard</div><div style="flex:1"></div><div class="tools"><button class="btn" id="theme" type="button">Тема</button></div></div></div><div class="wrap">'
            '<div class="hero" style="grid-template-columns:1fr"><div><h1>Стан QA-конвеєра</h1><div class="u">Explorer → Planner → Assertion Engine → Bug Validator · оновлено %s</div></div></div>%s<div class="projects">%s</div>'
            '<div class="grid g2">%s%s</div></div>') % (esc(when(dt.datetime.now().isoformat(timespec="seconds"))), k, "".join(cards) or '<div class="empty">Проєктів ще немає</div>',
                                                         card("Час за днями", chart), card("Бюджети й ліміти", '<div class="meters">%s</div>' % (meters or '<div class="empty">Бюджетів не задано (cost_budget_*)</div>')))
    return _page("QA Dashboard", body)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def build(root=ROOT, cfg=None, usage_state=None, only=None):
    """Генерує дашборди проєктів і зведення. Повертає {"index": шлях, "projects": {назва: шлях}}."""
    cfg = cfg or {}
    pdir = os.path.join(root, "projects")
    names = sorted(d for d in os.listdir(pdir) if os.path.isdir(os.path.join(pdir, d))) if os.path.isdir(pdir) else []
    projects = {p["name"]: p for p in cfg.get("projects") or []}
    ledger = cost.load(os.path.join(root, "cost-ledger.jsonl"))
    out, items = {}, []
    for n in names:
        D = collect(os.path.join(pdir, n), projects.get(n), ledger)
        items.append(D)
        if only and n != only:
            continue
        path = os.path.join(pdir, n, "dashboard.html")
        _write(path, render_project(D, cfg, usage_state))
        out[n] = path
    index = os.path.join(root, "dashboard", "index.html")
    _write(index, render_index(items, cfg, usage_state, ledger))
    return {"index": index, "projects": out}


if __name__ == "__main__":
    import sys
    res = build(only=sys.argv[1] if len(sys.argv) > 1 else None)
    print(res["index"])
    for k, v in res["projects"].items():
        print(k, v)
