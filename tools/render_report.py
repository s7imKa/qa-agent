#!/usr/bin/env python3
"""report.json -> report.html (один самодостатній файл зі вбудованими скріншотами) + report.md.

Використання:  python3 tools/render_report.py projects/shop/reports/2026-11-17_1640_abc123/report.json
Лише стандартна бібліотека Python 3.9+.
"""
import base64
import html
import json
import mimetypes
import os
import sys

import dashboard as _dash

SEV_ORDER = ["critical", "major", "minor", "trivial"]
SEV_UA = {"critical": "Критичний", "major": "Важливий", "minor": "Незначний", "trivial": "Косметичний"}
STATUS_UA = {"pass": "Пройдено", "fail": "Провалено", "blocked": "Заблоковано", "skipped": "Пропущено"}
TYPE_UA = {"positive": "Позитивний", "negative": "Негативний", "edge": "Граничний", "ui": "UI",
           "a11y": "Доступність", "seo": "SEO", "perf": "Швидкодія", "smoke": "Smoke"}
MAX_EMBED_BYTES = 35 * 1024 * 1024  # щоб HTML влазив у Telegram (ліміт 50 МБ)


def e(v):
    return html.escape("" if v is None else str(v))


def as_list(v):
    if v is None:
        return []
    if isinstance(v, list):
        return v
    return [v]


class Embedder:
    def __init__(self, base_dir):
        self.base_dir = base_dir
        self.total = 0
        self.skipped = 0

    def src(self, rel):
        path = rel if os.path.isabs(rel) else os.path.join(self.base_dir, rel)
        if not os.path.isfile(path):
            return None
        size = os.path.getsize(path)
        if self.total + size > MAX_EMBED_BYTES:
            self.skipped += 1
            return rel  # відносне посилання — працюватиме, якщо відкрити з папки звіту
        self.total += size
        mime = mimetypes.guess_type(path)[0] or "image/png"
        with open(path, "rb") as f:
            return "data:%s;base64,%s" % (mime, base64.b64encode(f.read()).decode("ascii"))


def badge(kind, value, label=None):
    return '<span class="b %s-%s">%s</span>' % (kind, e(value), e(label or value))


def ol(items):
    items = as_list(items)
    if not items:
        return '<p class="muted">—</p>'
    return "<ol>" + "".join("<li>%s</li>" % e(i) for i in items) + "</ol>"


REQ_UA = {"met": ("✔ Виконано", "ok"), "partial": ("◐ Частково", "warn"), "not_met": ("✖ Не виконано", "bad"),
          "untestable": ("? Не перевірити", "warn"), "not_checked": ("… Не перевірено", "warn")}

VERIFY_UA = {"reproduced": ("✔ Відтворено незалежним агентом", "ok"),
             "partial": ("◐ Відтворено частково", "warn"),
             "blocked": ("⚠ Кроки неточні: незалежний агент не зміг їх виконати", "warn"),
             "not_reproduced": ("✖ Незалежний агент не відтворив", "bad"),
             "error": ("… Незалежну перевірку не завершено", "warn")}


def refs_html(x):
    refs = as_list(x.get("code_refs"))
    return ("<p><b>Код:</b> %s</p>" % ", ".join("<code>%s</code>" % e(r) for r in refs)) if refs else ""


def verify_html(b, emb):
    v = b.get("verification")
    if not v:
        return ""
    label, cls = VERIFY_UA.get(v.get("result"), (e(v.get("result")), "warn"))
    out = ["<div class='verify %s'><b>%s</b>" % (cls, e(label))]
    if v.get("observed"):
        out.append("<p><b>Побачив:</b> %s</p>" % e(v["observed"]))
    if v.get("notes"):
        out.append("<p><b>Нотатки:</b> %s</p>" % e(v["notes"]))
    shots = [x for x in (emb.src(p) for p in as_list(v.get("evidence"))) if x]
    if shots:
        out.append("<div class='shots'>%s</div>" % "".join("<img src='%s' alt='перевірка %s' loading='lazy'>" % (x, e(b.get("id"))) for x in shots))
    out.append("</div>")
    return "".join(out)


def bug_markdown(b):
    lines = ["**%s: %s**" % (b.get("id", ""), b.get("title", "")), "",
             "Важливість: %s" % SEV_UA.get(b.get("severity"), b.get("severity", "")),
             "Розділ: %s" % b.get("area", ""), "URL: %s" % b.get("url", "")]
    if b.get("viewport"):
        lines.append("Екран: %s" % b["viewport"])
    if b.get("task"):
        lines.append("Задача Jira: %s" % b["task"])
    if b.get("related_change"):
        lines.append("Пов'язана зміна: %s" % b["related_change"])
    if b.get("preconditions"):
        lines += ["", "Передумови: %s" % b["preconditions"]]
    lines += ["", "Кроки відтворення:"]
    lines += ["%d. %s" % (i + 1, s) for i, s in enumerate(as_list(b.get("steps")))]
    lines += ["", "Очікуваний результат: %s" % b.get("expected", ""),
              "Фактичний результат: %s" % b.get("actual", "")]
    if b.get("console"):
        lines += ["", "Консоль:"] + ["    " + c for c in as_list(b["console"])]
    if b.get("network"):
        lines += ["", "Мережа:"] + ["    " + n for n in as_list(b["network"])]
    if b.get("suggestion"):
        lines += ["", "Підказка: %s" % b["suggestion"]]
    return "\n".join(lines)



_SMAP = {"pass": "passed", "fail": "failed", "blocked": "blocked", "skipped": "skipped"}
_SEV_CLS = {"critical": ("c-failed", "sw-failed"), "major": ("c-ph4", "sw-ph4"), "minor": ("c-blocked", "sw-blocked"), "trivial": ("c-skipped", "sw-skipped")}
_SEV_W = {"critical": 3.0, "major": 2.0, "minor": 1.0, "trivial": 0.25}


def _stack(rows):
    """rows: [(мітка, {статус: n})] → смуги з кольоровими сегментами (pass/fail/blocked/skipped)."""
    mx = max((sum(d.values()) for _l, d in rows), default=0) or 1
    out = []
    for label, d in rows:
        segs = "".join('<span class="seg-%s" style="width:%.2f%%" title="%s: %d"></span>' % (_SMAP[k], d[k] / mx * 100, e(STATUS_UA[k]), d[k]) for k in _SMAP if d.get(k))
        out.append('<div class="srow"><span class="sl" title="%s">%s</span><div class="sbar">%s</div><span class="sv">%d</span></div>' % (e(label), e(label), segs, sum(d.values())))
    return "".join(out) or '<div class="muted">Даних немає</div>'


def quality_score(bugs, tcs, st_count):
    """Індекс якості 0..100: 55% частка пройдених кейсів, 35% відсутність серйозних багів, 10% частка багів, відтворених незалежним агентом."""
    denom = st_count["pass"] + st_count["fail"] + st_count["blocked"]
    if not tcs or not denom:
        return None
    weight = sum(_SEV_W.get(b.get("severity"), 0.25) for b in bugs)
    verified = sum(1 for b in bugs if (b.get("verification") or {}).get("result") in ("reproduced", "partial"))
    ratio = (verified / len(bugs)) if bugs else 1.0
    return round(100 * (0.55 * st_count["pass"] / denom + 0.35 * (1 - min(1.0, weight / 6.0)) + 0.10 * ratio))


def kpi_strip(r, bugs, doubtful, tcs, sev_count, st_count, ch):
    k = _dash.kpi
    denom = st_count["pass"] + st_count["fail"] + st_count["blocked"]
    rate = round(100 * st_count["pass"] / denom) if denom else None
    verified = sum(1 for b in bugs if (b.get("verification") or {}).get("result") in ("reproduced", "partial"))
    items = [k("Багів", len(bugs), ("сумнівних: %d" % len(doubtful)) if doubtful else "підтверджених", "fail" if sev_count["critical"] or sev_count["major"] else "warn" if bugs else "ok", icon="⚑"),
             k("Критичних і важливих", sev_count["critical"] + sev_count["major"], "треба виправити першими", "fail" if sev_count["critical"] + sev_count["major"] else "ok", icon="▲"),
             k("Тест-кейсів", len(tcs), "пройдено %d, провалено %d" % (st_count["pass"], st_count["fail"]), icon="☰"),
             k("Успішність", ("%d%%" % rate) if rate is not None else "—", "серед виконаних", "ok" if rate is not None and rate >= 90 else "warn" if rate is not None else "", icon="✔")]
    if bugs:
        items.append(k("Відтворено незалежно", "%d з %d" % (verified, len(bugs)), "перевірка окремим агентом", "ok" if verified == len(bugs) else "warn", icon="◎"))
    if ch:
        items.append(k("Змін у коді", "%d" % len(as_list(ch.get("commits"))), "комітів · файлів: %d" % len(as_list(ch.get("files"))), icon="⎇"))
    return '<div class="kpis">%s</div>' % "".join(items)


def stats_html(r, bugs, doubtful, tcs, sev_count, st_count, reqs, reg, auto, ch):
    """Статистика звіту: розподіли багів і тест-кейсів, перевірка багів, зміни в коді, вимоги, регресія."""
    D = _dash
    out = []
    sev_parts = [(SEV_UA[s], sev_count[s], _SEV_CLS[s][0]) for s in SEV_ORDER]
    sev_card = '<div class="card center statcard"><h2>Баги за важливістю</h2>%s%s</div>' % (
        D.donut(sev_parts, center=str(len(bugs)), sub="багів"), D.legend([(SEV_UA[s], sev_count[s], _SEV_CLS[s][1]) for s in SEV_ORDER]))
    st_card = '<div class="card center statcard"><h2>Тест-кейси за статусом</h2>%s%s</div>' % (
        D.donut([(STATUS_UA[s], st_count[s], "c-" + _SMAP[s]) for s in STATUS_UA], center=str(len(tcs)), sub="кейсів"),
        D.legend([(STATUS_UA[s], st_count[s], "sw-" + _SMAP[s]) for s in STATUS_UA]))
    ver = {k: sum(1 for b in bugs + doubtful if (b.get("verification") or {}).get("result") == k) for k in VERIFY_UA}
    denom = st_count["pass"] + st_count["fail"] + st_count["blocked"]
    rate = (100 * st_count["pass"] / denom) if denom else 0
    flaky = sum(1 for b in bugs if b.get("flaky"))
    auto_cases = sum(1 for t in tcs if t.get("automate"))
    prog = ('<div class="pbar">%s</div>' % "".join('<span class="seg-%s" style="width:%.2f%%" title="%s: %d"></span>' % (_SMAP[k], st_count[k] / (len(tcs) or 1) * 100, e(STATUS_UA[k]), st_count[k]) for k in _SMAP if st_count[k]))
    third = ('<div class="card statcard"><h2>Якість прогону</h2><div class="big">%s</div><div class="note">кейсів пройдено серед виконаних</div>%s%s</div>' % (
        ("%d%%" % round(rate)) if denom else "—", prog,
        D.legend([("відтворено", ver["reproduced"], "sw-passed"), ("частково", ver["partial"], "sw-blocked"), ("не відтворено", ver["not_reproduced"], "sw-failed"), ("нестабільних", flaky, "sw-error")]) +
        '<div class="note">Для автоматизації позначено кейсів: <b>%d</b></div>' % auto_cases))
    out.append('<div class="grid3">%s%s%s</div>' % (sev_card, st_card, third))
    types, areas = {}, {}
    for t in tcs:
        for dct, key in ((types, TYPE_UA.get(t.get("type"), t.get("type") or "інше")), (areas, t.get("area") or "—")):
            d = dct.setdefault(key, {})
            d[t.get("status")] = d.get(t.get("status"), 0) + 1
    top_areas = sorted(areas.items(), key=lambda kv: -sum(kv[1].values()))[:10]
    out.append('<div class="grid2"><div class="card"><h2>Кейси за типом</h2>%s</div><div class="card"><h2>Кейси за розділами</h2>%s</div></div>' % (
        _stack(sorted(types.items(), key=lambda kv: -sum(kv[1].values()))), _stack(top_areas)))
    bug_areas = {}
    for b in bugs:
        bug_areas[b.get("area") or "—"] = bug_areas.get(b.get("area") or "—", 0) + 1
    left = '<div class="card"><h2>Баги за розділами</h2>%s</div>' % D.hbars(sorted(bug_areas.items(), key=lambda kv: -kv[1])[:8], "fail") if bug_areas else \
        '<div class="card ok"><h2>Баги за розділами</h2><p class="muted">Підтверджених багів немає 🎉</p></div>'
    right = ""
    if ch:
        dirs = {}
        for f in as_list(ch.get("files")):
            top = str(f).split("/")[0] if "/" in str(f) else "(корінь)"
            dirs[top] = dirs.get(top, 0) + 1
        mapped = as_list(ch.get("mapped_areas"))
        tested = sum(1 for m in mapped if m.get("tested", True))
        right = '<div class="card"><h2>Зміни в коді</h2>%s%s</div>' % (
            D.legend([("комітів", len(as_list(ch.get("commits"))), "sw-accent"), ("файлів", len(as_list(ch.get("files"))), "sw-accent2"), ("зон перевірено", "%d з %d" % (tested, len(mapped)), "sw-passed")]),
            D.hbars(sorted(dirs.items(), key=lambda kv: -kv[1])[:6], "accent2"))
    out.append('<div class="grid2">%s%s</div>' % (left, right) if right else left)
    extra = []
    if reqs:
        rc = {k: sum(1 for q in reqs if q.get("status") == k) for k in REQ_UA}
        extra.append('<div class="card"><h2>Вимоги Jira</h2>%s</div>' % D.legend([(REQ_UA[k][0].split(" ", 1)[1], rc[k], {"met": "sw-passed", "partial": "sw-blocked", "not_met": "sw-failed"}.get(k, "sw-skipped")) for k in REQ_UA if rc[k]]))
    sm = (reg or {}).get("summary")
    if sm:
        extra.append('<div class="card"><h2>Регресійні автотести</h2>%s</div>' % D.legend([("пройшло", sm.get("passed", 0), "sw-passed"), ("впало", sm.get("failed", 0), "sw-failed"), ("нестабільних", sm.get("flaky", 0), "sw-blocked")]))
    if auto:
        extra.append('<div class="card"><h2>Автотести цього прогону</h2>%s</div>' % D.legend([("створено", len(as_list(auto.get("created"))), "sw-passed"), ("не вдалось", len(as_list(auto.get("failed"))), "sw-failed"), ("усього в наборі", auto.get("total", 0), "sw-accent")]))
    if extra:
        out.append('<div class="grid2">%s</div>' % "".join(extra))
    return "".join(out)


def render_html(r, base_dir):
    emb = Embedder(base_dir)
    bugs = sorted(as_list(r.get("bugs")),
                  key=lambda b: (SEV_ORDER.index(b.get("severity")) if b.get("severity") in SEV_ORDER else 9,
                                 b.get("id", "")))
    doubtful = as_list(r.get("doubtful_bugs"))
    reqs = as_list(r.get("requirements"))
    reg, auto = r.get("regression") or {}, r.get("automation") or {}
    tcs = as_list(r.get("test_cases"))
    qs = as_list(r.get("questions"))
    ch = r.get("changes") or {}
    env = r.get("environment") or {}
    scope = r.get("scope") or {}

    sev_count = {s: sum(1 for b in bugs if b.get("severity") == s) for s in SEV_ORDER}
    st_count = {s: sum(1 for t in tcs if t.get("status") == s) for s in STATUS_UA}
    areas = sorted({b.get("area", "") for b in bugs if b.get("area")})

    out = []
    w = out.append
    w("<!DOCTYPE html><html lang='uk'><head><meta charset='utf-8'>")
    w("<meta name='viewport' content='width=device-width,initial-scale=1'>")
    w("<title>%s</title><style>%s</style></head><body>" % (e(r.get("title") or "QA-звіт"), CSS))

    # ---------- шапка ----------
    score = quality_score(bugs, tcs, st_count)
    tags = []
    if ch.get("to"):
        tags.append("коміт %s" % str(ch.get("to"))[:10])
    if env.get("browser"):
        tags.append(env.get("browser"))
    for vp in as_list(env.get("viewports")):
        tags.append(vp)
    if r.get("project"):
        tags.append("проєкт " + str(r.get("project")))
    w("<header><div class='wrap'><div class='hero'>%s<div><div class='kicker'>QA-звіт · %s</div><h1>%s</h1>" % (
        _dash.ring(score, 120, "якість"), e(r.get("date", "")), e(r.get("title") or r.get("project") or "QA-звіт")))
    w("<div class='meta'><a href='%s' target='_blank' rel='noopener'>%s</a></div><div class='tags'>%s</div></div>" % (
        e(r.get("target")), e(r.get("target")), "".join("<span class='tag'>%s</span>" % e(t) for t in tags)))
    w("<button class='themebtn' id='theme' type='button'>Тема</button></div>")
    w("<div class='strip'>%s</div></div></header>" % kpi_strip(r, bugs, doubtful, tcs, sev_count, st_count, ch))

    # ---------- вкладки ----------
    tabs = [("overview", "Огляд"), ("bugs", "Баги (%d%s)" % (len(bugs), (" + %d сумнівних" % len(doubtful)) if doubtful else "")), ("tests", "Тест-кейси (%d)" % len(tcs))]
    if ch:
        tabs.append(("changes", "Зміни в коді"))
    if reqs:
        tabs.append(("reqs", "📋 Вимоги (%d)" % len(reqs)))
    if reg or auto:
        tabs.append(("auto", "🧪 Автотести"))
    if qs:
        tabs.append(("questions", "❓ Питання (%d)" % len(qs)))
    w("<nav class='tabs'><div class='wrap'>")
    for i, (tid, label) in enumerate(tabs):
        w("<button data-tab='%s'%s>%s</button>" % (tid, " class='on'" if i == 0 else "", e(label)))
    w("</div></nav><main class='wrap'>")

    # ---------- огляд ----------
    w("<section id='tab-overview' class='tab on'>")
    w("<div class='card'><h2>Резюме</h2><p>%s</p></div>" % e(r.get("summary", "—")))
    w(stats_html(r, bugs, doubtful, tcs, sev_count, st_count, reqs, reg, auto, ch))
    cov = r.get("coverage")
    if cov:
        rows = "".join("<tr><td>%s</td><td><code>%s</code></td><td>%d / %d</td><td>%s</td></tr>" % (e(a.get("area")), e(", ".join(as_list(a.get("files"))[:3])), a.get("have", 0), a.get("need", 0),
                                                                                    "<span class='b st-pass'>покрито</span>" if a.get("covered") else "<span class='b st-fail'>прогалина</span>") for a in as_list(cov.get("required")))
        passes = as_list(cov.get("passes"))
        w("<div class='card %s'><h2>Покриття змін (Coverage Gate)</h2><p class='muted'>Виконано кейсів: <b>%d</b> (мінімум %d). Дотестувань: <b>%d</b>%s.</p>%s%s</div>" % (
            "ok" if cov.get("ok") else "warn", cov.get("executed", 0), cov.get("min_total", 0), len(passes),
            (" (додано кейсів: %d)" % sum(p.get("cases_added", 0) + p.get("cases_updated", 0) for p in passes)) if passes else "",
            ("<table class='list'><thead><tr><th>Область</th><th>Файли</th><th>Кейсів</th><th></th></tr></thead><tbody>%s</tbody></table>" % rows) if rows else "",
            ("<ul class='top'>%s</ul>" % "".join("<li>%s</li>" % e(g) for g in as_list(cov.get("gaps"))[:8])) if cov.get("gaps") else ""))
    if qs:
        w("<div class='card warn'><h2>❓ Агенту потрібне уточнення (%d)</h2><p>Відповідай у Telegram "
          "реплаєм на повідомлення з питанням — відповідь запишеться в карту проєкту.</p></div>" % len(qs))
    top = [b for b in bugs if b.get("severity") in ("critical", "major")][:5]
    if top:
        w("<div class='card'><h2>Що виправити першим</h2><ul class='top'>")
        for b in top:
            w("<li>%s <a href='#%s' class='jump'>%s — %s</a></li>" % (
                badge("sev", b.get("severity"), SEV_UA.get(b.get("severity"))), e(b.get("id")), e(b.get("id")), e(b.get("title"))))
        w("</ul></div>")
    w("<div class='grid2'>")
    w("<div class='card'><h2>Що перевірено</h2>%s</div>" % ol(scope.get("explored")))
    w("<div class='card'><h2>Не перевірялось</h2>%s" % ol(scope.get("out_of_scope")))
    if scope.get("focus"):
        w("<p><b>Фокус:</b> %s</p>" % e(scope.get("focus")))
    w("</div></div>")
    if r.get("recommendations"):
        w("<div class='card'><h2>Рекомендації</h2>%s</div>" % ol(r.get("recommendations")))
    w("</section>")

    # ---------- баги ----------
    w("<section id='tab-bugs' class='tab'>")
    if not bugs:
        w("<div class='card ok'><h2>Підтверджених багів не знайдено 🎉</h2></div>" if doubtful
          else "<div class='card ok'><h2>Багів не знайдено 🎉</h2></div>")
    else:
        w("<div class='filters'><input id='q' type='search' placeholder='Пошук по багах…'>")
        w("<div class='chips' id='sevf'>")
        for s in SEV_ORDER:
            if sev_count[s]:
                w("<label><input type='checkbox' value='%s' checked> %s (%d)</label>" % (s, SEV_UA[s], sev_count[s]))
        w("</div>")
        if len(areas) > 1:
            w("<select id='areaf'><option value=''>Усі розділи</option>%s</select>" %
              "".join("<option>%s</option>" % e(a) for a in areas))
        w("</div>")
        w("<table class='list'><thead><tr><th>ID</th><th>Назва</th><th>Важливість</th><th>Розділ</th></tr></thead><tbody>")
        for b in bugs:
            w("<tr class='bugrow' data-sev='%s' data-area='%s' data-target='%s'><td><code>%s</code></td><td>%s%s</td><td>%s</td><td>%s</td></tr>" % (
                e(b.get("severity")), e(b.get("area")), e(b.get("id")), e(b.get("id")), e(b.get("title")),
                " <span class='b flaky'>нестабільний</span>" if b.get("flaky") else "",
                badge("sev", b.get("severity"), SEV_UA.get(b.get("severity"))), e(b.get("area"))))
        w("</tbody></table>")

        for b in bugs:
            w("<article class='bug card' id='%s' data-sev='%s' data-area='%s'>" % (e(b.get("id")), e(b.get("severity")), e(b.get("area"))))
            w("<div class='bughead'><div><code>%s</code> %s %s</div>" % (
                e(b.get("id")), badge("sev", b.get("severity"), SEV_UA.get(b.get("severity"))),
                "<span class='b flaky'>нестабільний</span>" if b.get("flaky") else ""))
            w("<button class='copy' data-md='%s'>📋 Скопіювати як задачу</button></div>" % e(bug_markdown(b)))
            w("<h3>%s</h3>" % e(b.get("title")))
            w(verify_html(b, emb))
            w("<dl class='kv'>")
            for k, label in (("area", "Розділ"), ("url", "Сторінка"), ("viewport", "Екран"),
                             ("task", "Задача Jira"), ("related_change", "Пов'язана зміна"), ("preconditions", "Передумови")):
                if b.get(k):
                    val = e(b[k])
                    if k == "url":
                        val = "<a href='%s' target='_blank' rel='noopener'>%s</a>" % (val, val)
                    w("<dt>%s</dt><dd>%s</dd>" % (label, val))
            w("</dl>")
            w("<h4>Кроки відтворення</h4>%s" % ol(b.get("steps")))
            w("<div class='grid2'><div class='exp'><h4>✅ Очікується</h4><p>%s</p></div>"
              "<div class='act'><h4>❌ Фактично</h4><p>%s</p></div></div>" % (e(b.get("expected")), e(b.get("actual"))))
            shots = [s for s in (emb.src(p) for p in as_list(b.get("evidence"))) if s]
            if shots:
                w("<h4>Скріншоти</h4><div class='shots'>%s</div>" % "".join(
                    "<img src='%s' alt='скріншот %s' loading='lazy'>" % (s, e(b.get("id"))) for s in shots))
            if b.get("console"):
                w("<h4>Консоль</h4><pre>%s</pre>" % e("\n".join(as_list(b["console"]))))
            if b.get("network"):
                w("<h4>Мережа</h4><pre>%s</pre>" % e("\n".join(as_list(b["network"]))))
            if b.get("how_found"):
                w("<h4>Як знайдено</h4><p>%s</p>" % e(b.get("how_found")))
            w(refs_html(b))
            if b.get("suggestion"):
                w("<div class='hint'><b>💡 Підказка розробнику:</b> %s</div>" % e(b.get("suggestion")))
            w("</article>")
    if doubtful:
        w("<h2 class='dbt'>🤔 Сумнівні баги (%d): незалежний агент їх не відтворив</h2>"
          "<p class='muted'>Не вважаються підтвердженими. Перегляньте вручну або уточніть кроки.</p>" % len(doubtful))
        for b in doubtful:
            w("<article class='bug card doubtful' id='%s' data-sev='%s' data-area='%s'><div class='bughead'><div><code>%s</code> %s</div></div>" % (
                e(b.get("id")), e(b.get("severity")), e(b.get("area")), e(b.get("id")),
                badge("sev", b.get("severity"), SEV_UA.get(b.get("severity")))))
            w("<h3>%s</h3>" % e(b.get("title")))
            w(verify_html(b, emb))
            w("<h4>Кроки відтворення</h4>%s" % ol(b.get("steps")))
            w("<div class='grid2'><div class='exp'><h4>✅ Очікується</h4><p>%s</p></div>"
              "<div class='act'><h4>❌ Заявлено</h4><p>%s</p></div></div></article>" % (e(b.get("expected")), e(b.get("actual"))))
    w("</section>")

    # ---------- тест-кейси ----------
    w("<section id='tab-tests' class='tab'>")
    w("<div class='filters'><input id='tq' type='search' placeholder='Пошук по тест-кейсах…'><div class='chips' id='stf'>")
    for s in STATUS_UA:
        if st_count[s]:
            w("<label><input type='checkbox' value='%s' checked> %s (%d)</label>" % (s, STATUS_UA[s], st_count[s]))
    w("</div></div>")
    w("<table class='list tc'><thead><tr><th>ID</th><th>Тест-кейс</th><th>Тип</th><th>Статус</th></tr></thead><tbody>")
    for t in tcs:
        bug_links = " ".join("<a href='#%s' class='jump'>%s</a>" % (e(x), e(x)) for x in as_list(t.get("bug_ids")))
        w("<tr class='tcrow' data-st='%s'><td><code>%s</code></td><td><details><summary>%s <span class='muted'>· %s</span></summary>"
          "<div class='tcbody'>%s<h4>Кроки</h4>%s<p><b>Очікується:</b> %s</p><p><b>Фактично:</b> %s</p>%s%s</div></details></td>"
          "<td>%s</td><td>%s</td></tr>" % (
              e(t.get("status")), e(t.get("id")), e(t.get("title")), e(t.get("area")),
              ("<p><b>Пов'язана зміна:</b> %s</p>" % e(t["related_change"])) if t.get("related_change") else "",
              ol(t.get("steps")), e(t.get("expected")), e(t.get("actual")),
              ("<p><b>Баги:</b> %s</p>" % bug_links) if bug_links else "", refs_html(t),
              e(TYPE_UA.get(t.get("type"), t.get("type", ""))),
              badge("st", t.get("status"), STATUS_UA.get(t.get("status"), t.get("status")))))
    w("</tbody></table></section>")

    # ---------- зміни ----------
    if ch:
        w("<section id='tab-changes' class='tab'>")
        w("<div class='card'><h2>Що змінилось</h2><p class='muted'><code>%s</code> → <code>%s</code></p><p>%s</p></div>" % (
            e(str(ch.get("from") or "")[:10]), e(str(ch.get("to") or "")[:10]), e(ch.get("analysis", ""))))
        if ch.get("mapped_areas"):
            w("<div class='card'><h2>Що вирішено перевірити</h2><table class='list'><thead><tr><th>Частина сайту</th><th>Чому</th><th>Файли</th><th></th></tr></thead><tbody>")
            for m in as_list(ch.get("mapped_areas")):
                w("<tr><td>%s</td><td>%s</td><td><code>%s</code></td><td>%s</td></tr>" % (
                    e(m.get("area")), e(m.get("reason")), e(", ".join(as_list(m.get("files")))),
                    "✅" if m.get("tested", True) else "⚠️ не перевірено"))
            w("</tbody></table></div>")
        if ch.get("commits"):
            w("<div class='card'><h2>Коміти</h2><ul class='commits'>")
            for c in as_list(ch.get("commits")):
                w("<li><code>%s</code> %s <span class='muted'>— %s</span></li>" % (
                    e(str(c.get("sha", ""))[:8]), e(c.get("title")), e(c.get("author"))))
            w("</ul></div>")
        if ch.get("files"):
            w("<div class='card'><h2>Змінені файли (%d)</h2><pre>%s</pre></div>" % (
                len(as_list(ch.get("files"))), e("\n".join(as_list(ch.get("files"))))))
        w("</section>")

    # ---------- питання ----------
    if reg or auto:
        w("<section id='tab-auto' class='tab'><div class='card'><h2>Регресійні автотести</h2>")
        sm = reg.get("summary")
        if sm:
            w("<p>Прогін набору перед дослідженням: <b>✔ %d з %d</b>%s%s.</p>" % (
                sm["passed"], sm["total"], (", ✖ впало %d" % sm["failed"]) if sm["failed"] else "",
                (", нестабільних %d" % sm["flaky"]) if sm["flaky"] else ""))
            reviews = {str(x.get("spec", "")).replace("specs/", "", 1): x for x in as_list(reg.get("review"))}
            if reg.get("failed"):
                VERDICT = {"bug": "🐞 справжня регресія", "outdated": "♻ тест застарів (у карантин)", "flaky": "〰 нестабільний"}
                w("<table class='list'><thead><tr><th>Тест</th><th>Помилка</th><th>Вердикт агента</th></tr></thead><tbody>")
                for f in as_list(reg.get("failed")):
                    rv = reviews.get(f.get("file", ""), {})
                    w("<tr><td><code>%s</code><div class='muted'>%s</div></td><td><pre>%s</pre></td><td>%s%s</td></tr>" % (
                        e(f.get("file")), e(f.get("title")), e(str(f.get("error", ""))[:400]), e(VERDICT.get(rv.get("verdict"), "—")),
                        ("<div class='muted'>%s</div>" % e(rv["note"])) if rv.get("note") else ""))
                w("</tbody></table>")
        if auto:
            w("<h3>Нові автотести з цього прогону: %d (усього в наборі: %d)</h3>" % (len(as_list(auto.get("created"))), auto.get("total", 0)))
            if auto.get("created"):
                w("<table class='list'><thead><tr><th>Файл</th><th>Кейс</th></tr></thead><tbody>%s</tbody></table>" % "".join(
                    "<tr><td><code>%s</code></td><td>%s %s</td></tr>" % (e(c.get("file")), e(c.get("tc")), e(c.get("title"))) for c in as_list(auto["created"])))
            if auto.get("failed"):
                w("<h3>Не вдалось автоматизувати (%d)</h3><table class='list'><tbody>%s</tbody></table>" % (
                    len(as_list(auto["failed"])), "".join("<tr><td><code>%s</code></td><td>%s</td></tr>" % (e(c.get("file")), e(c.get("reason"))) for c in as_list(auto["failed"]))))
        w("<p class='muted'>Файли лежать у projects/&lt;проєкт&gt;/tests/ — їх можна віддати розробникам.</p></div></section>")
    if reqs:
        w("<section id='tab-reqs' class='tab'><div class='card'><h2>Вимоги із задач Jira</h2>")
        by_task = {}
        for q in reqs:
            by_task.setdefault(q.get("task") or "—", []).append(q)
        for task, items in by_task.items():
            w("<h3>%s</h3><table class='list'><thead><tr><th>ID</th><th>Вимога</th><th>Статус</th><th>Тест-кейси</th></tr></thead><tbody>" % e(task))
            for q in items:
                label, cls = REQ_UA.get(q.get("status"), (e(q.get("status")), "warn"))
                tcs_links = " ".join("<a href='#' class='jump'>%s</a>" % e(x) for x in as_list(q.get("test_case_ids")))
                w("<tr><td><code>%s</code></td><td>%s%s</td><td><span class='b req-%s'>%s</span></td><td>%s</td></tr>" % (
                    e(q.get("id")), e(q.get("text")), ("<div class='muted'>%s</div>" % e(q["note"])) if q.get("note") else "",
                    cls, e(label), tcs_links or "—"))
            w("</tbody></table>")
        w("</div></section>")
    if qs:
        w("<section id='tab-questions' class='tab'>")
        for q in qs:
            w("<div class='card warn'><h3>%s · %s</h3>%s</div>" % (
                e(q.get("id")), e(q.get("question")),
                ("<p class='muted'>%s</p>" % e(q.get("context"))) if q.get("context") else ""))
        w("</section>")

    if emb.skipped:
        w("<p class='muted'>Частину скріншотів (%d) не вбудовано через розмір — вони лежать у папці screenshots/ поруч зі звітом.</p>" % emb.skipped)
    w("</main><div id='lb'><img alt=''></div><div id='toast'>Скопійовано</div><script>%s</script></body></html>" % JS)
    return "".join(out)


def render_md(r):
    bugs = as_list(r.get("bugs"))
    tcs = as_list(r.get("test_cases"))
    L = ["# %s" % (r.get("title") or "QA-звіт"), "", "%s · %s" % (r.get("target", ""), r.get("date", "")), "",
         "## Резюме", "", r.get("summary", ""), ""]
    L += ["## Баги (%d)" % len(bugs), ""]
    for b in sorted(bugs, key=lambda b: SEV_ORDER.index(b.get("severity")) if b.get("severity") in SEV_ORDER else 9):
        L += [bug_markdown(b), "", "---", ""]
    L += ["## Тест-кейси (%d)" % len(tcs), "", "| ID | Тест-кейс | Розділ | Статус |", "|---|---|---|---|"]
    for t in tcs:
        L.append("| %s | %s | %s | %s |" % (t.get("id", ""), str(t.get("title", "")).replace("|", "/"),
                                           t.get("area", ""), STATUS_UA.get(t.get("status"), t.get("status", ""))))
    if r.get("regression") or r.get("automation"):
        sm = (r.get("regression") or {}).get("summary") or {}
        au = r.get("automation") or {}
        L += ["", "## Автотести", "", "Регресія: %s. Нових автотестів: %d (усього %d)." % (
            ("%d/%d пройшло" % (sm.get("passed", 0), sm.get("total", 0))) if sm else "набору ще не було",
            len(au.get("created") or []), au.get("total", 0))]
    if r.get("requirements"):
        L += ["", "## Вимоги із задач Jira (%d)" % len(as_list(r["requirements"])), "", "| ID | Задача | Вимога | Статус | Тест-кейси |", "|---|---|---|---|---|"]
        for q in as_list(r["requirements"]):
            L.append("| %s | %s | %s | %s | %s |" % (q.get("id", ""), q.get("task", ""), str(q.get("text", "")).replace("|", "/"),
                                                    REQ_UA.get(q.get("status"), (q.get("status", ""),))[0], ", ".join(as_list(q.get("test_case_ids")))))
    if r.get("doubtful_bugs"):
        L += ["", "## Сумнівні баги (%d): незалежний агент не відтворив" % len(as_list(r["doubtful_bugs"])), ""]
        for b in as_list(r["doubtful_bugs"]):
            v = b.get("verification") or {}
            L += [bug_markdown(b), "", "_Перевірка: %s. %s_" % (v.get("result", ""), v.get("observed", "")), "", "---", ""]
    if r.get("questions"):
        L += ["", "## Питання", ""] + ["- **%s** %s" % (q.get("id", ""), q.get("question", "")) for q in as_list(r["questions"])]
    return "\n".join(L) + "\n"


_DCSS = _dash.CSS
_VARS = _DCSS[:_DCSS.index("*{box-sizing")]  # змінні кольорів світлої й темної тем: той самий дизайн, що в дашборді
_CHARTS = "\n".join(l for l in _DCSS.splitlines() if l.startswith((".ring", ".kpis", ".kpi", ".kl", ".trend", ".legend", ".sw-passed", ".donut", ".c-ph", ".srow", ".sbar", ".meters")))
REPORT_CSS = """
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:radial-gradient(1100px 460px at 8% -10%,color-mix(in srgb,var(--accent) 15%,transparent),transparent),radial-gradient(900px 440px at 100% 0,color-mix(in srgb,var(--accent2) 11%,transparent),transparent),var(--bg);
color:var(--text);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif;min-height:100vh}
.wrap{max-width:1180px;margin:0 auto;padding:0 22px}a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12.5px;background:var(--card2);padding:1px 6px;border-radius:6px;border:1px solid var(--line)}
pre{font-family:ui-monospace,Menlo,monospace;font-size:12.5px;background:var(--card2);border:1px solid var(--line);border-radius:12px;padding:12px 14px;overflow:auto;white-space:pre-wrap}
header{padding:26px 0 8px}
.hero{display:grid;grid-template-columns:auto 1fr auto;gap:26px;align-items:center;padding:24px 28px;border-radius:22px;background:linear-gradient(135deg,color-mix(in srgb,var(--accent) 22%,var(--card)),var(--card) 58%);border:1px solid var(--line);box-shadow:var(--shadow)}
.kicker{color:var(--muted);font-size:12.5px;text-transform:uppercase;letter-spacing:.09em;font-weight:700}
h1{margin:4px 0 6px;font-size:28px;letter-spacing:-.4px}.meta{color:var(--muted);font-size:14px;word-break:break-all}
.tags{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}.tag{font-size:12px;font-weight:700;padding:3px 10px;border-radius:999px;background:var(--card2);border:1px solid var(--line);color:var(--accent2)}
.themebtn{border:1px solid var(--line);background:var(--card);color:var(--text);padding:8px 14px;border-radius:10px;cursor:pointer;font-weight:600;font-size:13px;font-family:inherit;align-self:start}.themebtn:hover{border-color:var(--accent)}
.strip{margin:18px 0 6px}
.tabs{position:sticky;top:0;z-index:10;backdrop-filter:blur(14px);background:color-mix(in srgb,var(--bg) 78%,transparent);border-bottom:1px solid var(--line);margin-top:14px}
.tabs .wrap{display:flex;gap:4px;overflow-x:auto;padding-top:10px;padding-bottom:10px}
.tabs button{border:0;background:transparent;color:var(--muted);padding:8px 15px;border-radius:999px;font-weight:600;font-size:13.5px;font-family:inherit;cursor:pointer;white-space:nowrap;transition:.15s}
.tabs button:hover{color:var(--text);background:var(--card)}.tabs button.on{background:var(--accent);color:#fff;box-shadow:0 6px 16px color-mix(in srgb,var(--accent) 40%,transparent)}
main{padding:22px 22px 60px}.tab{display:none}.tab.on{display:block}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:18px 20px;margin-bottom:16px;box-shadow:var(--shadow)}
.card h2{margin:0 0 10px;font-size:16.5px}.card h3{margin:6px 0 10px;font-size:16.5px}h4{margin:16px 0 6px;font-size:13px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px}
.card.warn{border-left:5px solid var(--warn)}.card.ok{border-left:5px solid var(--ok)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:16px}.grid3{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px;margin-bottom:16px}.grid3 .card{margin:0}
@media(max-width:760px){.grid2,.hero{grid-template-columns:1fr}}
.center{text-align:center}.center .legend{justify-content:center}.note{color:var(--muted);font-size:13px}
.muted{color:var(--muted)}.ph{margin:0 0 12px;font-size:19px}
.b{display:inline-block;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:700;color:#fff;background:var(--skip);white-space:nowrap}
.sev-critical{background:var(--fail)}.sev-major{background:color-mix(in srgb,var(--fail) 55%,var(--warn))}.sev-minor{background:var(--warn);color:#1b1500}.sev-trivial{background:var(--skip)}
.st-pass{background:var(--ok)}.st-fail{background:var(--fail)}.st-blocked{background:var(--err)}.st-skipped{background:var(--skip)}
.b.req-ok{background:var(--ok)}.b.req-warn{background:transparent;color:var(--warn);border:1px solid var(--warn)}.b.req-bad{background:var(--fail)}
.verify{border-radius:12px;padding:10px 14px;margin:10px 0;border:1px solid var(--line);background:var(--card2)}
.verify.ok{border-color:var(--ok)}.verify.warn{border-color:var(--warn)}.verify.bad{border-color:var(--fail)}.verify p{margin:4px 0}
.dbt{margin-top:30px}.bug.doubtful{opacity:.88}.b.flaky{background:transparent;color:var(--warn);border:1px solid var(--warn)}
.filters{display:flex;flex-wrap:wrap;gap:12px;align-items:center;margin-bottom:14px}
.filters input[type=search],.filters select{padding:10px 14px;border-radius:12px;border:1px solid var(--line);background:var(--card);color:var(--text);font:inherit;min-width:240px}
.filters input[type=search]:focus{outline:2px solid var(--accent);outline-offset:1px}
.chips{display:flex;gap:12px;flex-wrap:wrap;font-size:14px}.chips label{background:var(--card);border:1px solid var(--line);padding:5px 12px;border-radius:999px;cursor:pointer}
table.list{width:100%;border-collapse:separate;border-spacing:0;background:var(--card);border:1px solid var(--line);border-radius:14px;overflow:hidden;margin-bottom:18px;font-size:14px}
.list th,.list td{text-align:left;padding:10px 14px;border-bottom:1px solid var(--line);vertical-align:top}.list tr:last-child td{border-bottom:0}
.list th{font-size:12px;color:var(--muted);text-transform:uppercase;letter-spacing:.5px;background:var(--card2)}
.bugrow,.tcrow{transition:.12s}.bugrow{cursor:pointer}.bugrow:hover,.tcrow:hover{background:color-mix(in srgb,var(--accent) 7%,transparent)}
details summary{cursor:pointer;font-weight:600;list-style:none}details summary::-webkit-details-marker{display:none}details summary:before{content:"▸";display:inline-block;margin-right:7px;color:var(--accent);transition:.15s}details[open] summary:before{transform:rotate(90deg)}.tcbody{padding:8px 0 4px}
article.bug{border-left:5px solid var(--fail);scroll-margin-top:70px}article.bug[data-sev=minor]{border-left-color:var(--warn)}article.bug[data-sev=trivial]{border-left-color:var(--skip)}article.bug.flash{outline:2px solid var(--accent)}
.bughead{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
.copy{border:1px solid var(--line);background:var(--card2);color:var(--text);border-radius:10px;padding:6px 12px;cursor:pointer;font:inherit;font-size:13px;font-weight:600}.copy:hover{border-color:var(--accent)}
dl.kv{display:grid;grid-template-columns:150px 1fr;gap:5px 14px;margin:0}dl.kv dt{color:var(--muted)}dl.kv dd{margin:0;word-break:break-all}
.exp,.act{border-radius:12px;padding:4px 14px}.exp{background:color-mix(in srgb,var(--ok) 11%,transparent)}.act{background:color-mix(in srgb,var(--fail) 11%,transparent)}
.shots{display:flex;gap:10px;flex-wrap:wrap}.shots img{max-height:220px;max-width:100%;border:1px solid var(--line);border-radius:10px;cursor:zoom-in}
.hint{margin-top:14px;background:color-mix(in srgb,var(--accent) 11%,transparent);border-radius:12px;padding:11px 14px}
ul.top,ul.commits{padding-left:0;list-style:none;margin:0}ul.top li,ul.commits li{padding:7px 0;border-top:1px solid var(--line)}ul.top li:first-child,ul.commits li:first-child{border-top:0}.jump{font-weight:600}
.statcard h2{margin-bottom:12px}.statcard .big{font-size:34px;font-weight:800;letter-spacing:-.5px}.pbar{height:12px;border-radius:99px;background:var(--card2);border:1px solid var(--line);overflow:hidden;display:flex;margin:8px 0}.pbar span{display:block;height:100%}
#lb{display:none;position:fixed;inset:0;background:rgba(5,8,20,.88);z-index:30;align-items:center;justify-content:center;cursor:zoom-out}#lb img{max-width:95vw;max-height:95vh;border-radius:12px}#lb.on{display:flex}
#toast{position:fixed;bottom:22px;left:50%;transform:translateX(-50%);background:#222;color:#fff;padding:9px 16px;border-radius:10px;opacity:0;transition:opacity .2s;z-index:40}#toast.on{opacity:1}
@media print{.tabs,.themebtn,.filters,.copy{display:none!important}body{background:#fff;color:#000}.tab{display:block!important}.card{box-shadow:none;page-break-inside:avoid}}
"""
CSS = _VARS + _CHARTS + REPORT_CSS

JS = r"""
(function(){var root=document.documentElement,sv=null;try{sv=localStorage.getItem('qa-theme')}catch(e){}
root.setAttribute('data-theme',sv||(window.matchMedia&&matchMedia('(prefers-color-scheme: light)').matches?'light':'dark'));
var tb=document.getElementById('theme');if(tb)tb.onclick=function(){var n=root.getAttribute('data-theme')==='dark'?'light':'dark';root.setAttribute('data-theme',n);try{localStorage.setItem('qa-theme',n)}catch(e){}};})();
(function(){
var $=function(s,r){return (r||document).querySelector(s)},$$=function(s,r){return Array.prototype.slice.call((r||document).querySelectorAll(s))};
function show(id){$$('.tabs button').forEach(function(b){b.classList.toggle('on',b.dataset.tab===id)});
 $$('.tab').forEach(function(t){t.classList.toggle('on',t.id==='tab-'+id)});}
$$('.tabs button').forEach(function(b){b.onclick=function(){show(b.dataset.tab);window.scrollTo(0,0)}});
function goBug(id){var el=document.getElementById(id);if(!el)return;show('bugs');el.scrollIntoView({behavior:'smooth'});
 el.classList.add('flash');setTimeout(function(){el.classList.remove('flash')},1500);}
$$('.jump').forEach(function(a){a.onclick=function(ev){ev.preventDefault();goBug(a.getAttribute('href').slice(1))}});
$$('.bugrow').forEach(function(r){r.onclick=function(){goBug(r.dataset.target)}});
function filterBugs(){var q=($('#q')||{}).value||'';q=q.toLowerCase();
 var sev=$$('#sevf input').filter(function(i){return i.checked}).map(function(i){return i.value});
 var area=($('#areaf')||{}).value||'';
 $$('.bugrow, article.bug').forEach(function(el){var ok=sev.indexOf(el.dataset.sev)>=0&&(!area||el.dataset.area===area)&&
  (!q||el.textContent.toLowerCase().indexOf(q)>=0||(el.dataset.target&&document.getElementById(el.dataset.target).textContent.toLowerCase().indexOf(q)>=0));
  el.style.display=ok?'':'none'})}
['#q','#areaf'].forEach(function(s){var el=$(s);if(el)el.oninput=filterBugs});$$('#sevf input').forEach(function(i){i.onchange=filterBugs});
function filterTc(){var q=(($('#tq')||{}).value||'').toLowerCase();var st=$$('#stf input').filter(function(i){return i.checked}).map(function(i){return i.value});
 $$('.tcrow').forEach(function(r){r.style.display=(st.indexOf(r.dataset.st)>=0&&(!q||r.textContent.toLowerCase().indexOf(q)>=0))?'':'none'})}
if($('#tq'))$('#tq').oninput=filterTc;$$('#stf input').forEach(function(i){i.onchange=filterTc});
var lb=$('#lb');$$('.shots img').forEach(function(i){i.onclick=function(){$('img',lb).src=i.src;lb.classList.add('on')}});lb.onclick=function(){lb.classList.remove('on')};
function toast(t){var x=$('#toast');x.textContent=t;x.classList.add('on');setTimeout(function(){x.classList.remove('on')},1400)}
$$('.copy').forEach(function(b){b.onclick=function(){var t=b.dataset.md;
 function fb(){var ta=document.createElement('textarea');ta.value=t;document.body.appendChild(ta);ta.select();try{document.execCommand('copy');toast('Скопійовано')}catch(e){toast('Не вдалося скопіювати')}ta.remove()}
 if(navigator.clipboard&&navigator.clipboard.writeText){navigator.clipboard.writeText(t).then(function(){toast('Скопійовано')},fb)}else fb()}});
})();
"""


def main(path):
    with open(path, encoding="utf-8") as f:
        r = json.load(f)
    base = os.path.dirname(os.path.abspath(path))
    html_path = os.path.join(base, "report.html")
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(render_html(r, base))
    with open(os.path.join(base, "report.md"), "w", encoding="utf-8") as f:
        f.write(render_md(r))
    return html_path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)
    print(main(sys.argv[1]))
