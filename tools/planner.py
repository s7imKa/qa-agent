"""Test Planner: детермінований генератор тест-кейсів із site-map.json. Без LLM, лише стандартна бібліотека.

Принципи:
- Очікуваний результат береться лише з фактів, які є в карті сайту, зі стандарту HTML (required, maxlength, type=email...)
  або з логічних інваріантів (скинути фільтр = повернутись до початкового стану). Усе інше позначається `needs_human_review`:
  планувальник бізнес-правил не вигадує.
- Нічого, що змінює дані, не запускається автоматично: відправка не-GET форм, видалення, оплата, завантаження файлів
  мають `destructive: true` і `execution_mode: "manual_review"`. Невалідні значення перевіряються через validity без відправки.
- У плані лише плейсхолдери ({{BASE_URL}}, {{QA_USER}}, {{QA_PASS}}) і зарезервований домен example.com: реальних логінів,
  паролів, токенів чи персональних даних планувальник не бачить і не пише.
- ID стабільні між запусками: хеш від ключа дедуплікації (категорія, сценарій, шаблон чи шлях, форма).
"""
import datetime as dt
import hashlib
import json
import os
import re

import explorer

VIEWPORTS = {"desktop": {"width": 1440, "height": 900}, "tablet": {"width": 768, "height": 1024}, "mobile": {"width": 390, "height": 844}}

SCHEMA_VERSION = 1
PRIORITIES = ("P0", "P1", "P2", "P3")
CATEGORIES = ("smoke", "navigation", "auth", "forms", "search", "filters", "tables", "edge_cases", "regression", "quality", "responsive", "visual", "accessibility", "api", "state")
ABBR = {"smoke": "SMK", "navigation": "NAV", "auth": "AUT", "forms": "FRM", "search": "SRC", "filters": "FLT", "tables": "TBL",
        "edge_cases": "EDG", "regression": "REG", "quality": "QLT", "responsive": "RSP", "visual": "VIS", "accessibility": "AXE", "api": "API", "state": "STA"}
BASES = ("site-map", "html-standard", "invariant", "generic", "unknown", "project-config")
PLAN_NAME = "test-plan.json"
SUMMARY_NAME = "test-plan-summary.md"
SCHEMA_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test-plan.schema.json")
DEFAULT_MAX_CASES = 120
DEFAULT_MAX_PER_PAGE = 12
STALE_HOURS = 24

BASE_URL = "{{BASE_URL}}"
QA_USER = "{{QA_USER}}"
QA_PASS = "{{QA_PASS}}"


# ---------------------------------------------------------------- схема й валідатор
def _obj(props, required=None):
    return {"type": "object", "properties": props, "required": required if required is not None else list(props)}


_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}
SCHEMA = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "QA-agent test plan",
    "type": "object",
    "required": ["schema_version", "generated", "project", "base_url", "site_map", "limits", "counts", "cases", "pages_without_tests",
                 "covered_pages", "limitations"],
    "properties": {
        "schema_version": {"type": "integer", "minimum": 1},
        "generated": _STR, "project": _STR, "base_url": _STR,
        "site_map": _obj({"crawl_id": _STR, "generated": {"type": ["string", "null"]}, "authenticated": {"type": ["boolean", "string"]},
                          "complete": {"type": "boolean"}, "stop_reason": _STR, "pages": {"type": "integer"}}),
        "limits": _obj({"max_cases": {"type": "integer", "minimum": 1}, "max_per_page": {"type": "integer", "minimum": 1}}),
        "counts": _obj({"total": {"type": "integer"}, "by_priority": {"type": "object"}, "by_category": {"type": "object"},
                        "manual_review": {"type": "integer"}, "needs_human_review": {"type": "integer"},
                        "deduplicated": {"type": "integer"}, "dropped_by_limit": {"type": "integer"}}),
        "cases": {"type": "array", "items": {
            "type": "object",
            "required": ["id", "title", "page", "category", "priority", "preconditions", "steps", "test_data", "expected_results",
                         "assertions", "source_evidence", "risk_level", "requires_auth", "destructive", "execution_mode",
                         "needs_human_review", "review_reasons", "changed"],
            "properties": {
                "id": {"type": "string", "pattern": "^TP-[A-Z]{3}-[0-9a-f]{8}$"},
                "title": {"type": "string", "minLength": 3},
                "page": {"type": "string", "minLength": 1},
                "category": {"type": "string", "enum": list(CATEGORIES)},
                "priority": {"type": "string", "enum": list(PRIORITIES)},
                "preconditions": _STRS,
                "steps": {"type": "array", "items": _STR, "minItems": 1},
                "test_data": {"type": "object"},
                "expected_results": {"type": "array", "minItems": 1, "items": _obj({
                    "text": {"type": "string", "minLength": 3}, "status": {"type": "string", "enum": ["known", "needs_human_review"]},
                    "basis": {"type": "string", "enum": list(BASES)}})},
                "assertions": {"type": "array", "items": _obj({"type": _STR, "basis": {"type": "string", "enum": list(BASES)}},
                                                              ["type", "basis"])},
                "source_evidence": _obj({"page": _STR, "kind": _STR, "facts": {"type": "array", "items": _STR, "minItems": 1},
                                         "changed": {"type": "boolean"}}, ["page", "facts", "changed"]),
                "risk_level": {"type": "string", "enum": ["low", "medium", "high"]},
                "requires_auth": {"type": "boolean"},
                "destructive": {"type": "boolean"},
                "execution_mode": {"type": "string", "enum": ["auto", "manual_review"]},
                "needs_human_review": {"type": "boolean"},
                "review_reasons": _STRS,
                "changed": {"type": "boolean"},
                "state": _obj({"id": _STR, "route": _STR, "nav_path": {"type": "array", "items": _obj({"text": _STR, "css": _STR}, ["text", "css"])}}, ["id", "route", "nav_path"]),
            }}},
        "pages_without_tests": {"type": "array", "items": _obj({"path": _STR, "reason": _STR})},
        "covered_pages": {"type": "array", "items": _obj({"group": _STR, "representative": _STR, "pages": _STRS})},
        "limitations": _STRS,
    },
}


def _type_ok(value, t):
    if isinstance(t, list):
        return any(_type_ok(value, x) for x in t)
    return {"string": isinstance(value, str), "integer": isinstance(value, int) and not isinstance(value, bool),
            "number": isinstance(value, (int, float)) and not isinstance(value, bool), "boolean": isinstance(value, bool),
            "array": isinstance(value, list), "object": isinstance(value, dict), "null": value is None}.get(t, False)


def validate(instance, schema=SCHEMA, path="$"):
    """Мінімальний валідатор JSON Schema (type, required, properties, items, enum, minLength, minItems, pattern, minimum).
    Повертає список помилок; порожній список означає, що документ коректний."""
    errs = []
    t = schema.get("type")
    if t and not _type_ok(instance, t):
        return ["%s: очікується %s" % (path, t)]
    if "enum" in schema and instance not in schema["enum"]:
        errs.append("%s: значення %r поза переліком" % (path, instance))
    if isinstance(instance, str):
        if len(instance) < schema.get("minLength", 0):
            errs.append("%s: рядок коротший за %d" % (path, schema["minLength"]))
        if "pattern" in schema and not re.search(schema["pattern"], instance):
            errs.append("%s: %r не відповідає шаблону" % (path, instance))
    if isinstance(instance, (int, float)) and not isinstance(instance, bool) and instance < schema.get("minimum", instance):
        errs.append("%s: менше за %s" % (path, schema["minimum"]))
    if isinstance(instance, dict):
        for k in schema.get("required", []):
            if k not in instance:
                errs.append("%s: немає поля %s" % (path, k))
        for k, sub in (schema.get("properties") or {}).items():
            if k in instance:
                errs += validate(instance[k], sub, "%s.%s" % (path, k))
    if isinstance(instance, list):
        if len(instance) < schema.get("minItems", 0):
            errs.append("%s: менше %d елементів" % (path, schema["minItems"]))
        if "items" in schema:
            for i, x in enumerate(instance):
                errs += validate(x, schema["items"], "%s[%d]" % (path, i))
    return errs


# ---------------------------------------------------------------- допоміжне
def _h(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:8]


def case_id(category, key):
    return "TP-%s-%s" % (ABBR[category], _h(category, key))


def _bump(p):
    return PRIORITIES[max(PRIORITIES.index(p) - 1, 0)]


def _path_of(url):
    return explorer._path(url)


def _loc(f):
    """Локатор поля: те, що є в карті. Порожній рядок означає «локатор невідомий»."""
    if f.get("selector"):
        return f["selector"]
    return 'input[name="%s"]' % f["name"] if f.get("name") else ""


def _fname(f):
    return f.get("name") or f.get("label") or f.get("selector") or f.get("type") or "поле"


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _own_blocked(page, base_url):
    """Заблоковані не-GET запити до СВОГО домену. Аналітика й інші сторонні beacon-запити (Google Analytics тощо) вмісту сторінки
    не змінюють: через них планувальник не має вважати очікування невідомим."""
    import urllib.parse
    base = (urllib.parse.urlsplit(base_url or "").hostname or "").lower()
    own = []
    for r in page.get("blocked_requests") or []:
        host = (urllib.parse.urlsplit(r.split(" ", 1)[-1]).hostname or "").lower()
        if not base or host == base or host.endswith("." + base):
            own.append(r)
    return own


def _scenario_problems(sc):
    actions = ("goto", "click", "reload", "expect_visible", "expect_hidden", "expect_storage", "expect_url")
    if not isinstance(sc, dict) or not sc.get("name") or not isinstance(sc.get("steps"), list) or not sc["steps"]:
        return ["потрібні name і steps"]
    bad = []
    for i, st in enumerate(sc["steps"], 1):
        if not isinstance(st, dict) or st.get("action") not in actions:
            bad.append("крок %d: дія %r не підтримується" % (i, (st or {}).get("action") if isinstance(st, dict) else st))
        elif st["action"] in ("click", "expect_visible", "expect_hidden") and not st.get("text"):
            bad.append("крок %d: потрібен text" % i)
        elif st["action"] in ("goto", "expect_url") and not (isinstance(st.get("path"), str) and st["path"].startswith("/")):
            bad.append("крок %d: path має починатися з /" % i)
        elif st["action"] == "expect_storage" and not (st.get("local") or st.get("cookie")):
            bad.append("крок %d: потрібен local або cookie" % i)
    return bad


def _fact(f):
    bits = ["тип %s" % f.get("type", "text")]
    for k, t in (("required", "required"), ("readonly", "readonly"), ("disabled", "disabled")):
        if f.get(k):
            bits.append(t)
    for k in ("maxlength", "minlength", "min", "max", "pattern"):
        if f.get(k):
            bits.append("%s=%s" % (k, f[k]))
    return "поле %s: %s" % (_fname(f), ", ".join(bits))


_TEXTY = ("text", "search", "tel", "url", "email", "password", "textarea", "")


def valid_value(f, login_form=False):
    """(значення, причина). Значення None означає, що валідне значення безпечно не придумати (причина пояснює чому)."""
    t = (f.get("type") or "text").lower()
    if t == "file":
        return None, "завантаження файлу"
    if f.get("pattern"):
        return None, "поле має pattern, а вигадувати значення під нього не можна"
    if t == "password":
        return (QA_PASS if login_form else "{{TEST_PASSWORD}}"), ""
    if t == "email":
        return "qa.planner@example.com", ""
    if t == "url":
        return "https://example.com", ""
    if t in ("number", "range"):
        lo, hi = _num(f.get("min")), _num(f.get("max"))
        if lo is not None and hi is not None:
            return str(int((lo + hi) // 2)), ""
        return str(int(lo)) if lo is not None else (str(int(hi)) if hi is not None else "1"), ""
    if t in ("date", "datetime-local", "month", "week", "time"):
        return (f.get("min") or {"date": "2030-01-01", "time": "12:00", "month": "2030-01", "week": "2030-W01"}.get(t, "2030-01-01T12:00")), ""
    if t == "tel":
        return "0000000000", ""
    if t in ("checkbox", "radio"):
        return "check", ""
    if t == "select":
        for o in f.get("options") or []:
            if o.get("value"):
                return o["value"], ""
        return None, "у select немає варіанта з непорожнім значенням"
    if t in _TEXTY or t == "textarea":
        v = "QA тест"
        ml = int(_num(f.get("minlength")) or 0)
        if len(v) < ml:
            v = v + "A" * (ml - len(v))
        mx = int(_num(f.get("maxlength")) or 0)
        return (v[:mx] if mx else v), ""
    return None, "невідомий тип поля %s" % t


def _er(text, status="known", basis="site-map"):
    return {"text": text, "status": status, "basis": basis}


def _unknown(text):
    return _er(text, "needs_human_review", "unknown")


def _a(type_, basis="site-map", **kw):
    d = {"type": type_, "basis": basis}
    d.update(kw)
    return d


# ---------------------------------------------------------------- побудова плану
class _Builder:
    def __init__(self, site_map, prev_map, project, cfg, now):
        self.m = site_map
        self.prev = prev_map
        self.project = project or {}
        self.cfg = cfg or {}
        self.now = now
        self.pages = site_map.get("pages") or []
        self.by_path = {p["path"]: p for p in self.pages}
        login = self.project.get("login") or {}
        self.has_login = bool(login.get("username"))  # самих значень не беремо: лише факт, що логін налаштований
        self.auth = site_map.get("authenticated")
        self.delta = explorer.diff(prev_map, site_map) if prev_map else None
        self.changed = set()
        self.delta_keys = {}
        if self.delta and self.delta.get("comparable") != "none":
            for key in ("new_pages", "more_forms", "changed", "newly_broken", "fixed"):
                for pth in self.delta.get(key) or []:
                    self.changed.add(pth)
                    self.delta_keys.setdefault(pth, []).append(key)
        self.cases = {}
        self.dedup = 0
        self.limitations = []
        self.no_tests = []
        self.covered = []
        self.seen_nav = set()

    # ---- створення кейсу
    def add(self, category, slug, key, page, title, priority, steps, expected, assertions=(), facts=(), test_data=None,
            risk=None, destructive=False, manual_reason="", preconditions=(), requires_auth=None, bump=True, kind=None):
        cid = case_id(category, "%s|%s" % (slug, key))
        if cid in self.cases:
            self.dedup += 1
            return None
        path = page["path"] if isinstance(page, dict) else page
        pg = page if isinstance(page, dict) else self.by_path.get(path, {})
        changed = path in self.changed
        if bump and changed and priority != "P0":
            priority = _bump(priority)
        if requires_auth is None:
            requires_auth = bool(self.auth is True and pg.get("kind") != "login")
        pre = list(preconditions)
        if requires_auth:
            pre.insert(0, "Виконано вхід тестовим користувачем (%s / %s)" % (QA_USER, QA_PASS))
        facts = [f for f in facts if f] or ["сторінка є в site-map.json"]
        risk = risk or self._risk(pg)
        mode = "manual_review" if (destructive or manual_reason) else "auto"
        reasons = [e["text"] for e in expected if e["status"] != "known"]
        if manual_reason:
            reasons.insert(0, manual_reason)
        state = {"id": pg["state_id"], "route": pg.get("route") or "/", "nav_path": pg.get("nav_path") or []} if pg.get("state_id") and pg.get("nav_path") else None
        case = {
            "id": cid, "title": title, "page": path, "category": category, "priority": priority, "preconditions": pre,
            "steps": list(steps), "test_data": test_data or {}, "expected_results": list(expected),
            "assertions": list(assertions), "risk_level": risk, "requires_auth": requires_auth, "destructive": bool(destructive),
            "execution_mode": mode, "needs_human_review": bool(reasons), "review_reasons": reasons, "changed": changed,
            "source_evidence": {"page": path, "kind": kind or pg.get("kind") or "", "facts": facts, "changed": changed,
                                **({"delta": self.delta_keys[path]} if path in self.delta_keys else {})},
        }
        if state:
            case["state"] = state
        self.cases[cid] = case
        return case

    def _risk(self, pg):
        r = pg.get("risk") or {}
        if r.get("payment") or r.get("destructive") or r.get("upload"):
            return "high"
        if r.get("auth") or any((f.get("method") or "get") != "get" for f in pg.get("forms") or []):
            return "medium"
        return "low"

    def open_steps(self, p):
        """Кроки входу на сторінку чи в стан SPA: відкрити маршрут і виконати шлях навігації (модуль, вкладка)."""
        steps = ["Відкрити %s%s" % (BASE_URL, p.get("route") or p["path"])]
        if p.get("state_id") and p.get("nav_path"):
            steps.append("Перейти в розділ: " + " → ".join("«%s»" % n["text"] for n in p["nav_path"]))
        return steps

    # ---- групування однотипних сторінок
    def _sig(self, p):
        shape = [[(f.get("type"), bool(f.get("required"))) for f in fm.get("fields") or []] for fm in p.get("forms") or []]
        return _h(p.get("kind"), json.dumps(shape), json.dumps([t.get("columns") for t in p.get("tables") or []]),
                  bool(p.get("search")), bool(p.get("filters")), bool(p.get("pagination")))

    def groups(self, testable):
        groups = {}
        for p in testable:
            if p.get("template") and ":" in p["template"]:
                key = "template:" + p["template"]
            elif p.get("kind") in ("form", "list", "detail") and (p.get("forms") or p.get("tables")):
                key = "structure:" + self._sig(p)
            else:
                key = "page:" + p["path"]
            groups.setdefault(key, []).append(p)
        return groups

    # ---- сценарії
    def smoke_state(self, p):
        """Smoke стану SPA: маршрут лишається очікуваним, видимі маркери стану (активна вкладка, заголовки, назва елемента навігації)."""
        markers = []
        for t in [(p.get("nav_path") or [{}])[-1].get("text")] + [x.get("text") for x in p.get("headings") or []] + [t.rstrip("*") for t in p.get("tabs") or [] if t.endswith("*")]:
            if t and t not in markers:
                markers.append(t)
        markers = markers[:5]
        route = p.get("route") or "/"
        exp = [_er("Після переходу адреса залишається %s" % route), _er("Видимі маркери стану: %s" % ", ".join("«%s»" % m for m in markers))]
        asr = [_a("url_path", expected=route), _a("state_marker_visible", texts=markers)]
        facts = ["стан SPA %s (%s)" % (p.get("state_id"), p.get("state_kind")), "шлях: " + " → ".join(n["text"] for n in p.get("nav_path") or [])]
        bad = [r for r in p.get("requests") or [] if (r.get("status") or 0) >= 400]
        if bad:
            exp.append(_unknown("Під час переходу були запити з кодом 4xx/5xx (%s): чи це очікувано, невідомо" % ", ".join(r["endpoint"] for r in bad[:3])))
        else:
            exp.append(_er("Під час переходу немає запитів із кодом 4xx/5xx", "known", "generic"))
            asr.append(_a("no_network_errors", "generic", expected=0))
        if p.get("load_state") == "timeout":
            exp.append(_unknown("Стан не встиг стабілізуватися під час обходу (завантаження не завершилось): вміст у карті міг бути неповним"))
        if p.get("blocked_requests"):
            exp.append(_unknown("Під час переходу заблоковано не-GET запити (%d): вміст міг завантажитись не повністю" % len(p["blocked_requests"])))
            facts.append("заблоковано запитів: %d" % len(p["blocked_requests"]))
        d = p.get("depth", 1)
        prio = "P0" if p.get("state_kind") == "module" and d <= 1 and p.get("kind") in ("list", "form") else ("P1" if d <= 1 else "P2")
        if p.get("state_kind") == "modal":
            prio = "P2"
        self.add("smoke", "state-open", p["path"], p, "Розділ SPA: %s" % " → ".join(n["text"] for n in p.get("nav_path") or []), prio, self.open_steps(p), exp, asr, facts)

    def smoke(self, p, group_key):
        if p.get("state_id") and p.get("state_kind") != "initial" and p.get("nav_path"):
            return self.smoke_state(p)
        d, st = p.get("depth", 0), p["status"]
        prio = "P0" if (d == 0 or p.get("kind") in ("login", "form", "list")) and d <= 1 else ("P1" if d <= 1 else ("P2" if d == 2 else "P3"))
        template = group_key.startswith("template:")
        key = group_key if template else p["path"]
        exp = [_er("Сторінка відкривається зі статусом %s і залишається на %s" % (st, p["path"]))]
        asr = [_a("http_status", expected=st), _a("url_path", expected=p["path"])]
        facts = ["status=%s" % st, "kind=%s" % p.get("kind"), "depth=%s" % p.get("depth", 0)]
        if p.get("title"):
            exp.append(_er("Заголовок сторінки не порожній"))
            asr.append(_a("title_non_empty"))
        if p.get("h1") == 1:
            exp.append(_er("На сторінці рівно один H1"))
            asr.append(_a("h1_count", expected=1))
            facts.append("h1=1")
        if p.get("console_errors"):
            exp.append(_unknown("На сторінці під час обходу були помилки консолі (%d): чи це очікувано, невідомо" % len(p["console_errors"])))
            facts.append("console_errors=%d" % len(p["console_errors"]))
        else:
            exp.append(_er("Нових помилок консолі немає", "known", "generic"))
            asr.append(_a("no_console_errors", "generic", expected=0))
        if p.get("failed_requests"):
            exp.append(_unknown("Під час обходу були запити з кодом 4xx/5xx (%d): чи це очікувано, невідомо" % len(p["failed_requests"])))
        else:
            exp.append(_er("Немає запитів із кодом 4xx/5xx і збоїв мережі", "known", "generic"))
            asr.append(_a("no_network_errors", "generic", expected=0))
        own_blocked = _own_blocked(p, self.m.get("base_url"))
        if own_blocked:
            exp.append(_unknown("Сторінка вантажить дані не-GET запитами свого домену, які обхід блокував: повний вміст у карті не видно"))
            facts.append("blocked_requests (свій домен)=%d" % len(own_blocked))
        elif p.get("blocked_requests"):
            facts.append("заблоковано сторонніх не-GET запитів (аналітика): %d" % len(p["blocked_requests"]))
        if p.get("login_wall"):
            facts.append("login_wall")
        pre = []
        rp = [r for r in p.get("reach_path") or [] if r.get("path")]
        if len(rp) > 1:
            pre.append("Шлях із головної: " + " → ".join(("«%s» " % r["via"] if r.get("via") else "") + r["path"] for r in rp[1:]))
        title = "Відкриття сторінки %s" % (p["template"] if template else p["path"])
        self.add("smoke", "open", key, p, title, prio, self.open_steps(p), exp, asr, facts, preconditions=pre)

    def navigation(self, p):
        if p.get("kind") == "login":
            return
        for zone, prio, label in (("nav", "P1" if p.get("depth", 0) == 0 else "P2", "меню"), ("footer", "P3", "підвалу")):
            links, seen = [], set()
            for l in p.get("links") or []:
                if l.get("zone") != zone or l.get("visible") is False or not (l.get("text") or "").strip():
                    continue  # приховані (мобільне меню, випадні списки) і безтекстові (логотип) посилання клікати нема сенсу
                to = _path_of(l.get("href"))
                tp = self.by_path.get(to)
                if not tp or to == p["path"] or to in seen or tp["status"] >= 400 or tp.get("error_kind"):
                    continue
                seen.add(to)
                links.append((l.get("text") or to, to, tp["status"]))
            links = links[:8]
            sig = (zone, tuple(sorted((t, to) for t, to, _s in links)))
            if not links or sig in self.seen_nav:  # однакове меню на кожній сторінці тестуємо один раз
                continue
            self.seen_nav.add(sig)
            steps, asr, exp = self.open_steps(p), [], []
            for text, to, status in links:
                steps += ["Натиснути посилання «%s»" % text, "Повернутися на %s" % p["path"]]
                exp.append(_er("Посилання «%s» веде на %s (статус %s)" % (text, to, status)))
                asr.append(_a("nav_link_leads_to", text=text, expected=to, status=status))
            self.add("navigation", "links-" + zone, "%s|%s" % (zone, _h(sig)), p, "Навігація: посилання %s (%d)" % (label, len(links)), prio, steps, exp, asr,
                     ["посилання %s у карті: %s" % (label, ", ".join(to for _t, to, _s in links))])
        chain = [_path_of(u) for u in (p.get("requested_urls") or [])][:5]
        if chain:
            self.add("navigation", "redirects", p["path"], p, "Старі адреси перенаправляють на %s" % p["path"], "P2",
                     ["Відкрити %s%s" % (BASE_URL, c) for c in chain],
                     [_er("Кожна адреса завершується на %s" % p["path"])], [_a("url_path", expected=p["path"], from_paths=chain)],
                     ["інші адреси привели на ту саму сторінку: %s" % ", ".join(chain)])

    def forms(self, p, group_key):
        template = group_key.startswith("template:")
        for i, fm in enumerate((p.get("forms") or [])[:3]):
            fields = [f for f in fm.get("fields") or [] if f.get("visible") is not False]
            if not fields:
                continue
            method = (fm.get("method") or "get").lower()
            fkey = "%s|%s|%s" % (group_key if template else p["path"], fm.get("action"), ",".join(sorted(_fname(f) for f in fields)))
            is_login = p.get("kind") == "login" or any(f.get("type") == "password" for f in fields) and len(fields) <= 3
            is_search = any(self._is_search(f) for f in fields) and method == "get"
            if is_search:
                continue  # пошук має власний сценарій
            if is_login:
                self._login(p, fm, fields, fkey)
                continue
            if not (method == "get" and (p.get("search") or p.get("filters"))):  # GET-форму пошуку чи фільтрів покривають окремі сценарії
                self._valid_submit(p, fm, fields, fkey, i, method)
            self._invalid_values(p, fm, fields, fkey, i)
            self._field_states(p, fm, fields, fkey, i)
            self._edge(p, fm, fields, fkey, i, method)

    @staticmethod
    def _is_search(f):
        text = " ".join([f.get("type") or "", f.get("name") or "", f.get("label") or "", f.get("placeholder") or ""]).lower()
        return f.get("type") == "search" or bool(re.search(r"(^|\W)(search|q|query|пошук|знайти|find)(\W|$)", text))

    def _login(self, p, fm, fields, fkey):
        req = [f for f in fields if f.get("required")]
        base_steps = self.open_steps(p)
        facts = [_fact(f) for f in fields][:6]
        if req:
            self.add("auth", "empty-validity", fkey, p, "Форма входу: порожні обов'язкові поля не проходять валідацію", "P0",
                     base_steps + ["Залишити обов'язкові поля порожніми", "Перевірити validity полів без відправки форми"],
                     [_er("Браузер вважає порожні обов'язкові поля невалідними (форма не відправляється)", "known", "html-standard")],
                     [_a("html_validity", "html-standard", target=_loc(f), flag="valueMissing", expected=True) for f in req if _loc(f)], facts,
                     test_data={"submit": "never"}, requires_auth=False)
        steps = base_steps + ["Ввести логін %s і пароль %s" % (QA_USER, QA_PASS), "Натиснути кнопку входу"]
        self.add("auth", "valid-login", fkey, p, "Вхід із тестовими обліковими даними", "P0", steps,
                 [_er("Після входу URL більше не є сторінкою входу %s" % p["path"], "known", "invariant"),
                  _unknown("Куди веде успішний вхід і що показується після нього, у site-map не описано")],
                 [_a("url_path_not", "invariant", expected=p["path"])], facts + ["форма входу: %d полів" % len(fields)],
                 test_data={"username": QA_USER, "password": QA_PASS}, requires_auth=False,
                 manual_reason="" if self.has_login else "У config.json для проєкту не налаштований тестовий логін")
        self.add("auth", "invalid-login", fkey, p, "Вхід із неправильним паролем", "P1",
                 base_steps + ["Ввести логін %s і свідомо неправильний пароль" % QA_USER, "Натиснути кнопку входу"],
                 [_unknown("Текст і поведінка помилки входу не описані в site-map")], [], facts,
                 test_data={"username": QA_USER, "password": "{{WRONG_PASSWORD}}"}, requires_auth=False,
                 manual_reason="Спроби входу з хибним паролем можуть заблокувати тестовий акаунт")

    def _valid_submit(self, p, fm, fields, fkey, i, method):
        data, skipped = {}, []
        for f in fields:
            if f.get("disabled") or f.get("readonly"):
                continue
            v, why = valid_value(f)
            if v is None:
                skipped.append("%s: %s" % (_fname(f), why))
            else:
                data[_fname(f)] = v
        sub = "/".join(fm.get("submit") or []) or "кнопку відправки"
        steps = self.open_steps(p) + ["Заповнити поля тестовими даними", "Натиснути «%s»" % sub]
        exp = [_unknown("Результат відправки форми (повідомлення про успіх, перехід, запис даних) у site-map не описаний")]
        for s in skipped:
            exp.append(_unknown("Валідне значення не підібрано: " + s))
        write = method != "get"
        self.add("forms", "valid-submit", fkey, p, "Форма %s: відправка з валідними даними" % (fm.get("action") or p["path"]), "P1", steps, exp, [],
                 [_fact(f) for f in fields][:6] + ["method=%s action=%s" % (method.upper(), fm.get("action") or "(та сама)")],
                 test_data={"fields": data}, destructive=write,
                 manual_reason=("Відправка %s-форми може створити чи змінити дані" % method.upper()) if write else "")

    def _invalid_values(self, p, fm, fields, fkey, i):
        steps, asr, exp, data, facts = self.open_steps(p), [], [], {}, []
        for f in fields:
            if f.get("disabled") or f.get("readonly") or not _loc(f):
                continue
            t, loc, name = (f.get("type") or "text").lower(), _loc(f), _fname(f)
            if f.get("required") and t not in ("checkbox", "radio", "select"):
                steps.append("Залишити поле «%s» порожнім" % name)
                asr.append(_a("html_validity", "html-standard", target=loc, flag="valueMissing", expected=True, value=""))
                exp.append(_er("Порожнє обов'язкове поле «%s» невалідне" % name, "known", "html-standard"))
                data[name] = ""
                facts.append(_fact(f))
            if t in ("email", "url"):
                bad = "not-an-email" if t == "email" else "not a url"
                steps.append("Ввести у «%s» значення «%s»" % (name, bad))
                asr.append(_a("html_validity", "html-standard", target=loc, flag="typeMismatch", expected=True, value=bad))
                exp.append(_er("Значення «%s» у полі «%s» невалідне за типом %s" % (bad, name, t), "known", "html-standard"))
                data[name + " (формат)"] = bad
                facts.append(_fact(f))
            if t in ("number", "range"):
                lo, hi = _num(f.get("min")), _num(f.get("max"))
                for bound, val, flag in ((lo, None if lo is None else str(int(lo) - 1), "rangeUnderflow"), (hi, None if hi is None else str(int(hi) + 1), "rangeOverflow")):
                    if val is not None:
                        steps.append("Ввести у «%s» значення %s" % (name, val))
                        asr.append(_a("html_validity", "html-standard", target=loc, flag=flag, expected=True, value=val))
                        exp.append(_er("Значення %s поза межами min/max поля «%s»" % (val, name), "known", "html-standard"))
                        data[name + " (межа %s)" % flag] = val
                        facts.append(_fact(f))
        if not asr:
            return
        steps.append("Перевірити validity полів без натискання кнопки відправки")
        self.add("forms", "invalid-values", fkey, p, "Форма %s: невалідні значення не проходять валідацію" % (fm.get("action") or p["path"]), "P1", steps, exp, asr,
                 facts[:8], test_data={"fields": data, "submit": "never"})

    def _field_states(self, p, fm, fields, fkey, i):
        ro = [f for f in fields if f.get("readonly") and _loc(f)]
        if ro:
            self.add("forms", "readonly", fkey, p, "Поля лише для читання не редагуються", "P2",
                     self.open_steps(p) + ["Спробувати ввести текст у «%s»" % _fname(f) for f in ro],
                     [_er("Значення readonly-поля «%s» не змінюється" % _fname(f), "known", "html-standard") for f in ro],
                     [_a("readonly_blocks_edit", "html-standard", target=_loc(f)) for f in ro], [_fact(f) for f in ro], test_data={"submit": "never"})
        sel = [f for f in fields if (f.get("type") == "select") and f.get("options") and _loc(f)]
        if sel:
            self.add("forms", "select-options", fkey, p, "Списки: набір варіантів збігається з картою сайту", "P2",
                     self.open_steps(p) + ["Прочитати варіанти списку «%s»" % _fname(f) for f in sel],
                     [_er("Варіанти списку «%s» (%d) збігаються із записаними в site-map" % (_fname(f), len(f["options"]))) for f in sel],
                     [_a("select_options_equal", target=_loc(f), expected=[o.get("value") for o in f["options"]]) for f in sel],
                     ["select «%s»: %d варіантів" % (_fname(f), len(f["options"])) for f in sel], test_data={"submit": "never"})

    def _edge(self, p, fm, fields, fkey, i, method):
        texty = [f for f in fields if (f.get("type") or "text") in _TEXTY and f.get("type") != "password" and not f.get("readonly")
                 and not f.get("disabled") and _loc(f)]
        if texty:
            steps, data, asr, exp = self.open_steps(p), {}, [], []
            for f in texty[:4]:
                name, mx = _fname(f), int(_num(f.get("maxlength")) or 0)
                long_len = (mx + 1) if mx else 300
                steps += ["У «%s» ввести лише пробіли" % name, "У «%s» ввести рядок із %d символів" % (name, long_len),
                          "У «%s» ввести спецсимволи <b>&\"'%%" % name, "У «%s» ввести emoji і кирилицю" % name]
                data[name] = {"whitespace": "   ", "long_length": long_len, "special": "<b>test</b>&\"'%", "unicode": "😀 Привіт"}
                if mx:
                    asr.append(_a("input_value_max_length", "html-standard", target=_loc(f), expected=mx))
                    exp.append(_er("У «%s» не вміщується більше %d символів (maxlength)" % (name, mx), "known", "html-standard"))
            steps.append("Не відправляти форму; стежити за помилками консолі")
            asr.append(_a("no_console_errors", "generic", expected=0))
            exp.append(_er("Введення крайніх значень не викликає помилок консолі", "known", "generic"))
            exp.append(_unknown("Як сайт обробляє пробіли, довгі значення та спецсимволи після відправки, у site-map не описано"))
            self.add("edge_cases", "text-extremes", fkey, p, "Форма %s: крайні значення в текстових полях" % (fm.get("action") or p["path"]), "P2", steps, exp, asr,
                     [_fact(f) for f in texty[:4]], test_data={"fields": data, "submit": "never"})
        if method != "get" and fm.get("submit"):
            self.add("edge_cases", "double-submit", fkey, p, "Форма %s: подвійний клік на відправку" % (fm.get("action") or p["path"]), "P2",
                     self.open_steps(p) + ["Заповнити поля валідними даними", "Швидко двічі натиснути «%s»" % "/".join(fm["submit"])],
                     [_unknown("Чи створюється дубль запису і як сайт реагує на повторне натискання, у site-map не описано")], [],
                     ["method=%s, є кнопка відправки" % method.upper()], destructive=True,
                     manual_reason="Подвійна відправка може створити дубль даних")

    def search(self, p):
        if not p.get("search"):
            return
        fields = [f for f in list(p.get("loose_fields") or []) + [x for fm in p.get("forms") or [] for x in fm.get("fields") or []]
                  if self._is_search(f) and f.get("visible") is not False]
        f = fields[0] if fields else None
        loc = _loc(f) if f else ""
        facts = ["search=%s" % p["search"]] + ([_fact(f)] if f else ["поле пошуку в карті не визначено"])
        no_loc = [] if loc else [_unknown("Локатор поля пошуку не визначено в site-map")]
        key = p["path"]
        prio = "P1" if p.get("depth", 0) <= 1 else "P2"
        self.add("search", "query", key, p, "Пошук: запит із результатами", prio,
                 self.open_steps(p) + ["Ввести у поле пошуку тестовий запит", "Запустити пошук"],
                 [_er("Пошук виконується без помилок консолі", "known", "generic"), _unknown("Які результати очікуються за тестовим запитом, у site-map не описано")] + no_loc,
                 [_a("no_console_errors", "generic", expected=0)], facts, test_data={"query": "qa-test", "locator": loc})
        self.add("search", "empty-query", key, p, "Пошук: порожній запит", prio,
                 self.open_steps(p) + ["Залишити поле пошуку порожнім", "Запустити пошук"],
                 [_er("Порожній запит не викликає помилок консолі", "known", "generic"), _unknown("Результат порожнього запиту (усі записи чи повідомлення) не описаний")] + no_loc,
                 [_a("no_console_errors", "generic", expected=0)], facts, test_data={"query": "", "locator": loc})
        if p.get("empty_state"):
            exp = [_er("Для запиту без збігів показується порожній стан (empty-state є на сторінці в site-map)", "known", "site-map")]
            asr = [_a("empty_state_visible", expected=True)]
        else:
            exp = [_unknown("Empty-state на сторінці в site-map не знайдено: що показується для запиту без результатів, невідомо")]
            asr = []
        self.add("search", "no-results", key, p, "Пошук: запит без результатів", "P2",
                 self.open_steps(p) + ["Ввести неіснуючий запит", "Запустити пошук"], exp + no_loc, asr,
                 facts + ["empty_state=%s" % bool(p.get("empty_state"))], test_data={"query": "zzz-qa-no-results-" + _h(p["path"]), "locator": loc})

    def filters(self, p):
        if not p.get("filters"):
            return
        facts = ["filters=%s" % p["filters"]]
        sel = [f for fm in p.get("forms") or [] for f in fm.get("fields") or [] if f.get("type") == "select" and f.get("options")][:2]
        key = p["path"]
        prio = "P1" if p.get("depth", 0) <= 1 else "P2"
        steps = self.open_steps(p) + ["Запам'ятати початкову кількість рядків і стан фільтрів"]
        steps += ["Вибрати у фільтрі «%s» не першу опцію" % _fname(f) for f in sel] or ["Застосувати будь-який фільтр"]
        self.add("filters", "apply", key, p, "Фільтри: застосування", prio, steps,
                 [_er("Застосування фільтра не викликає помилок консолі", "known", "generic"), _unknown("Які саме дані мають лишитись після фільтра, у site-map не описано")],
                 [_a("no_console_errors", "generic", expected=0)], facts + [_fact(f) for f in sel],
                 test_data={"filters": {_fname(f): (f["options"][-1].get("value")) for f in sel}})
        self.add("filters", "reset", key, p, "Фільтри: скидання повертає початковий стан", prio,
                 steps + ["Скинути фільтри"],
                 [_er("Після скидання кількість рядків і стан фільтрів збігаються з початковими", "known", "invariant")],
                 [_a("reset_restores_baseline", "invariant")], facts)

    def tables(self, p):
        for t in (p.get("tables") or [])[:2]:
            cols = t.get("columns") or []
            key = "%s|%s" % (p["path"], ",".join(cols))
            prio = "P1" if p.get("depth", 0) <= 1 else "P2"
            if cols:
                self.add("tables", "columns", key, p, "Таблиця: колонки (%s)" % ", ".join(cols[:5]), prio,
                         self.open_steps(p) + ["Прочитати заголовки таблиці"],
                         [_er("Колонки таблиці: %s" % ", ".join(cols))], [_a("table_columns_equal", expected=cols)],
                         ["таблиця: колонки %s, рядків %s" % (", ".join(cols), t.get("rows", 0))])
            if t.get("sortable") and cols:
                self.add("tables", "sort", key, p, "Таблиця: сортування за колонкою «%s»" % cols[0], prio,
                         self.open_steps(p) + ["Запам'ятати кількість рядків", "Натиснути заголовок «%s»" % cols[0]],
                         [_er("Кількість рядків не змінюється після сортування", "known", "invariant"),
                          _unknown("Напрям і правила сортування за колонкою не описані в site-map")],
                         [_a("table_row_count_stable", "invariant", action="sort", column=cols[0])], ["таблиця має ознаки сортування (aria-sort або кнопка в заголовку)"])
        if p.get("pagination") and p.get("tables"):
            self.add("tables", "pagination", p["path"], p, "Таблиця: пагінація вперед і назад", "P1" if p.get("depth", 0) <= 1 else "P2",
                     self.open_steps(p) + ["Запам'ятати вміст першої сторінки", "Перейти на наступну сторінку", "Повернутися на першу"],
                     [_er("Після повернення вміст першої сторінки збігається з початковим", "known", "invariant"),
                      _unknown("Розмір сторінки і загальна кількість записів у site-map не описані")],
                     [_a("table_row_count_stable", "invariant", action="paginate"), _a("no_console_errors", "generic", expected=0)], ["пагінація є на сторінці"])

    def regression(self, p):
        path = p["path"]
        keys = self.delta_keys.get(path)
        if not keys:
            return
        facts = ["зміни з минулого обходу: %s" % ", ".join(keys)]
        asr = [_a("http_status", expected=p["status"])]
        exp = [_er("Сторінка відповідає статусу %s із поточної карти" % p["status"])]
        forms = p.get("forms") or []
        if forms:
            names = [[_fname(f) for f in fm.get("fields") or []] for fm in forms]
            asr += [_a("form_count", expected=len(forms)), _a("form_field_names", expected=names)]
            exp.append(_er("Є %d форм(и) з полями за поточною картою" % len(forms)))
            facts.append("форм: %d" % len(forms))
        if p.get("tables"):
            asr += [_a("table_columns_equal", expected=t.get("columns") or []) for t in p["tables"][:2]]
            exp.append(_er("Колонки таблиць збігаються з поточною картою"))
        btn = [b["text"] for b in p.get("buttons") or [] if b.get("visible") is not False][:6]
        if btn:
            asr.append(_a("buttons_present", expected=btn))
            exp.append(_er("Є кнопки: " + ", ".join(btn)))
        prio = "P0" if "newly_broken" in keys else "P1"
        self.add("regression", "changed", path, p, "Регресія: змінена сторінка %s" % path, prio,
                 self.open_steps(p) + ["Порівняти форми, таблиці та кнопки з поточною картою"], exp, asr, facts, bump=False)

    def quality(self, p, group_key):
        if p.get("state_id") and p.get("state_kind") != "initial":
            return  # стани SPA ділять один документ: lang, title і H1 перевіряє кейс початкового стану
        key = group_key
        exp, asr, facts = [], [], []
        if p.get("lang"):
            exp.append(_er("Атрибут lang документа: %s" % p["lang"]))
            asr.append(_a("html_lang", expected=p["lang"]))
            facts.append("lang=%s" % p["lang"])
        if p.get("title"):
            exp.append(_er("Заголовок сторінки не порожній"))
            asr.append(_a("title_non_empty"))
        if p.get("h1") == 1:
            exp.append(_er("На сторінці рівно один H1", "known", "generic"))
            asr.append(_a("h1_count", "generic", expected=1))
        # у карті H1 не один (наприклад, застосунок ExtJS без H1): вимагати «один H1» не можна, тож цієї перевірки в кейсі немає
        facts.append("h1=%s%s" % (p.get("h1"), "" if p.get("h1") == 1 else " (вимогу «один H1» не застосовано)"))
        # мобільну перевірку вимагаємо лише від сторінок, що заявили адаптивність (meta viewport): десктопна адмінка її не обіцяє
        for w, h in (((1440, 900), (390, 844)) if p.get("viewport_meta", True) else ((1440, 900),)):
            exp.append(_er("На %dx%d немає горизонтального переповнення й елементів поза межами екрана" % (w, h), "known", "generic"))
            asr.append(_a("no_horizontal_overflow", "generic", viewport={"width": w, "height": h}))
            asr.append(_a("elements_within_viewport", "generic", viewport={"width": w, "height": h}))
        self.add("quality", "basics", key, p, "Базова якість сторінки типу %s" % (p.get("template") or p.get("kind")), "P3",
                 self.open_steps(p) + ["Перевірити lang, title і кількість H1"], exp, asr, facts)

    def risks(self, p):
        r = p.get("risk") or {}
        base = self.open_steps(p)
        if r.get("destructive"):
            self.add("regression", "destructive-actions", p["path"], p, "Небезпечні дії на сторінці: %s" % ", ".join(r["destructive"][:3]), "P2",
                     base + ["Знайти кнопки: " + ", ".join(r["destructive"][:5]), "Перевірити наявність підтвердження (без підтвердження дії)"],
                     [_unknown("Чи вимагає сайт підтвердження перед видаленням чи скасуванням, у site-map не описано")], [],
                     ["risk.destructive: " + ", ".join(r["destructive"][:5])], destructive=True,
                     manual_reason="Дія видаляє чи скасовує дані: виконує лише людина на тестових записах", bump=False)
        if r.get("payment"):
            self.add("regression", "payment", p["path"], p, "Оплата на сторінці %s" % p["path"], "P2", base + ["Дійти до кроку оплати, не підтверджуючи її"],
                     [_unknown("Поведінка оплати в тестовому режимі у site-map не описана")], [], ["risk.payment=true"], destructive=True,
                     manual_reason="Оплата: лише людина і лише в тестовому режимі платіжної системи", bump=False)
        if r.get("upload"):
            self.add("forms", "upload", p["path"], p, "Завантаження файлу на сторінці %s" % p["path"], "P2", base + ["Вибрати тестовий файл і завантажити"],
                     [_unknown("Допустимі типи й розмір файлів у site-map не описані")], [], ["risk.upload=true"], destructive=True,
                     manual_reason="Завантаження створює файл на сервері", bump=False)

    def spa(self, p):
        self.add("smoke", "spa-sections", p["path"], p, "SPA: основні розділи інтерфейсу", "P1",
                 self.open_steps(p) + ["Пройти пункти меню й кнопки верхнього рівня: " + ", ".join(b["text"] for b in (p.get("buttons") or [])[:5])],
                 [_unknown("Розділи SPA відкриваються кнопками, обхід їх не бачив: очікувані результати невідомі")], [],
                 ["kind=spa-shell, посилань %s, кнопок %d" % (p.get("link_count", 0), len(p.get("buttons") or []))])

    def responsive(self, p):
        """Планшет і телефон: переповнення, елементи за межами екрана, розмір цілей натискання. Лише для сторінок із meta viewport."""
        if (p.get("state_id") and p.get("state_kind") != "initial") or p.get("viewport_meta", True) is False:
            return
        for name, extra in (("tablet", []), ("mobile", [("touch_targets", "Цілі натискання не менші за 24x24 px (WCAG 2.2, 2.5.8)")])):
            vp = VIEWPORTS[name]
            tag = "%s %dx%d" % (name, vp["width"], vp["height"])
            asr = [_a("no_horizontal_overflow", "generic", viewport=vp), _a("elements_within_viewport", "generic", viewport=vp)] + [_a(t, "generic", viewport=vp) for t, _x in extra]
            exp = [_er("Немає горизонтального скролу й елементів поза екраном (%s)" % tag, "known", "generic")] + [_er(t_, "known", "generic") for _t, t_ in extra]
            self.add("responsive", name, p["path"], p, "Адаптивність: %s, %s" % (name, p["path"]), "P2" if p.get("depth", 0) <= 1 else "P3",
                     self.open_steps(p) + ["Змінити розмір вікна на %dx%d" % (vp["width"], vp["height"]), "Перевірити переповнення й розмір цілей"], exp, asr,
                     ["meta viewport є: сторінка заявляє адаптивність", "depth=%s" % p.get("depth", 0)])

    def visual(self, p):
        """Зламана верстка: непрогружені зображення, обрізаний текст, накладання елементів (евристики, тому з низькою впевненістю)."""
        if p.get("state_id") and p.get("state_kind") != "initial":
            return
        asr = [_a("no_broken_images", "generic"), _a("no_clipped_text", "generic"), _a("no_overlapping_elements", "generic")]
        exp = [_er("Усі видимі зображення завантажені", "known", "generic"), _er("Текст не обрізається без крапок", "known", "generic"),
               _er("Інтерактивні елементи не накладаються один на одного", "known", "generic")]
        self.add("visual", "layout", p["path"], p, "Верстка: зображення, обрізання, накладання (%s)" % p["path"], "P3", self.open_steps(p) + ["Перевірити верстку на 1440x900"], exp, asr,
                 ["евристичні перевірки верстки: збіги потребують погляду людини"])

    def accessibility(self, p):
        """Доступність через axe-core: порушення WCAG 2.x A/AA рівня serious і critical."""
        d = p.get("depth", 0)
        self.add("accessibility", "axe", p["path"], p, "Доступність (axe-core): %s" % p["path"], "P2" if d <= 1 else "P3", self.open_steps(p) + ["Запустити axe-core (WCAG 2.x A і AA)"],
                 [_er("Немає порушень WCAG 2.x A/AA рівня serious чи critical (axe-core)", "known", "generic")],
                 [_a("axe_no_violations", "generic", tags=["wcag2a", "wcag2aa"], impact_min="serious")], ["axe-core перевіряє стандарт, а не бізнес-правила сайту"])

    def api(self, p):
        """API: запити, які сторінка робить сама під час відкриття (з її авторизацією): статус, тип, поля JSON. Лише GET власного домену."""
        smp = [x for x in p.get("api_samples") or [] if x.get("own") and x.get("method") == "GET" and x.get("status") == 200 and "json" in (x.get("content_type") or "")][:6]
        if not smp:
            return
        key = ",".join(sorted(x["endpoint"] for x in smp))
        asr = [_a("api_observed", method="GET", endpoint=x["endpoint"], status=200, content_type=x["content_type"], json_keys=x.get("json_keys") or []) for x in smp]
        exp = [_er("GET %s відповідає 200, %s%s" % (x["endpoint"], x["content_type"], (", поля: " + ", ".join((x.get("json_keys") or [])[:6])) if x.get("json_keys") else "")) for x in smp]
        self.add("api", "observed", _h(key), p, "API: запити сторінки (%d) %s" % (len(smp), p["path"]), "P2" if p.get("depth", 0) <= 1 else "P3", self.open_steps(p) + ["Перехопити XHR/fetch під час завантаження"],
                 exp, asr, ["api_samples: " + ", ".join(x["endpoint"] for x in smp)])

    def state_cases(self):
        """Сценарії стану (кошик, авторизація, збереження після перезавантаження) задає ЛЮДИНА в project["state_scenarios"]: планувальник їх не вигадує.
        Автоматично виконується лише сценарій із safe=true і mutates=false; решта manual_review."""
        for sc in self.project.get("state_scenarios") or []:
            bad = _scenario_problems(sc)
            if bad:
                self.limitations.append("Сценарій стану «%s» відхилено: %s" % (str((sc or {}).get("name"))[:40], "; ".join(bad[:2])))
                continue
            mutates = bool(sc.get("mutates"))
            safe = sc.get("safe") is True and not mutates
            path = sc.get("page") if isinstance(sc.get("page"), str) and sc["page"].startswith("/") else "/"
            steps = ["Відкрити %s%s" % (BASE_URL, path)] + ["%s %s" % (st["action"], st.get("text") or st.get("path") or st.get("local") or st.get("cookie") or "") for st in sc["steps"]]
            exp = [_er("Сценарій «%s»: усі кроки й очікування виконуються (задано в конфігурації проєкту)" % str(sc["name"])[:60], "known", "project-config")]
            self.add("state", "scenario", sc["name"], path, "Стан: %s" % str(sc["name"])[:80], "P1", steps, exp, [_a("state_scenario", "project-config", name=str(sc["name"])[:60], steps=sc["steps"])],
                     ["сценарій задано в project.state_scenarios"], destructive=mutates, manual_reason="" if safe else "Сценарій змінює дані чи не позначений safe=true: виконує людина",
                     requires_auth=bool(sc.get("requires_auth")), bump=False)

    def session_case(self, p):
        self.add("state", "session-reload", p["path"], p, "Сесія переживає перезавантаження (%s)" % p["path"], "P1", self.open_steps(p) + ["Перезавантажити сторінку"],
                 [_er("Після перезавантаження користувач лишається авторизованим", "known", "invariant")], [_a("session_survives_reload", "invariant")],
                 ["карту зібрано із входом: сторінка потребує авторизації"], requires_auth=True)

    # ---- основний прохід
    def run(self):
        m = self.m
        testable, skipped = [], []
        for p in self.pages:
            if p.get("login_wall"):
                skipped.append((p, "екран входу замість сторінки (сесія не діяла)"))
            elif p.get("error_kind") or p["status"] >= 400:
                kind = p.get("error_kind") or "http"
                skipped.append((p, "сторінка недоступна (%s %s): це дефект для звіту, а не сценарій" % (kind, p["status"] or "")))
            else:
                testable.append(p)
        for p, why in skipped:
            self.no_tests.append({"path": p["path"], "reason": why})
        # обхід відкрив лише потрібне, тож представником групи беремо змінену або найближчу до кореня сторінку
        groups = self.groups(testable)
        for key, members in groups.items():
            members.sort(key=lambda x: (x["path"] not in self.changed, x.get("depth", 0), x["path"]))
            rep = members[0]
            if len(members) > 1:
                self.covered.append({"group": key, "representative": rep["path"], "pages": [x["path"] for x in members[1:]]})
            self.smoke(rep, key)
            if rep.get("kind") == "spa-shell" and not any(x.get("state_id") and x.get("state_kind") != "initial" for x in self.pages):
                self.spa(rep)
            self.navigation(rep)
            self.forms(rep, key)
            self.search(rep)
            self.filters(rep)
            self.tables(rep)
            self.risks(rep)
            self.quality(rep, "kind:%s|%s" % (rep.get("kind"), key if key.startswith("template:") else rep.get("kind")))
            self.responsive(rep)
            self.visual(rep)
            self.accessibility(rep)
            self.api(rep)
        auth_pages = sorted((p for p in testable if p.get("kind") != "login" and not p.get("state_id")), key=lambda x: (x.get("depth", 0), x["path"]))
        if self.auth is True and auth_pages:
            self.session_case(auth_pages[0])
        self.state_cases()
        for p in testable:  # зміни перевіряємо на кожній зміненій сторінці, навіть якщо вона не представник групи
            self.regression(p)
            if p["path"] in self.changed and not any(c["page"] == p["path"] for c in self.cases.values() if c["category"] == "smoke"):
                self.smoke(p, "page:" + p["path"])
        self._limitations(testable)
        return self._finish()

    def _limitations(self, testable):
        m, lim = self.m, self.limitations
        if not m.get("complete"):
            lim.append("Карта сайту неповна (stop_reason=%s): сторінки поза картою планом не покриті%s." % (
                m.get("stop_reason"), (", не відкрито посилань: %s" % m["skipped"]["limit"]) if (m.get("skipped") or {}).get("limit") else ""))
        if self.auth is False and self.has_login:
            lim.append("Обхід виконано без входу: закриті розділи в плані відсутні, кейси не позначені як потребують входу.")
        if self.auth == "expired":
            lim.append("Сесія входу під час обходу застаріла: більшість сторінок могла опинитись за екраном входу, план неповний.")
        if self.auth is True:
            lim.append("Карта зібрана із входом: усі кейси, окрім входу, позначені requires_auth. Які сторінки доступні без входу, обхід не перевіряв.")
        if len(self.pages) <= 2 or any(p.get("kind") == "spa-shell" for p in self.pages):
            lim.append("Схоже на SPA: розділи відкриваються кнопками, а обхід їх не натискає, тому сценаріїв мало і вони загальні.")
        states = [p for p in self.pages if p.get("state_id") and p.get("state_kind") != "initial"]
        if states:
            lim.append("SPA-режим: %d станів (модулі, вкладки, модальні вікна) відтворюються кліками по навігації за шляхом із карти; якщо меню зміниться, кейс стане failed з низькою впевненістю." % len(states))
            spa = next((p.get("spa") for p in self.pages if p.get("spa")), {}) or {}
            if spa.get("hidden_nav"):
                lim.append("Приховане меню SPA не натискалось (%d елементів): розділи за ним не покриті." % len(spa["hidden_nav"]))
            skipped = sorted({x.get("text") for x in spa.get("skipped_nav") or [] if x.get("reason") in ("mutating_text", "deny_list")})
            if skipped:
                lim.append("Не відкривались за політикою безпеки (дія змінює дані чи вихід): %s. Безпечні назви розділів можна дозволити в `spa.allow_texts`." % ", ".join(skipped[:8]))
            if any(p.get("load_state") == "timeout" for p in states):
                lim.append("Деякі стани не встигли стабілізуватися під час обходу (таймаут завантаження).")
        elif m.get("spa_enabled"):
            lim.append("SPA-режим був увімкнений, але станів не знайдено: перевір `spa.nav_selectors` для проєкту.")
        post = m.get("post_analysis") or []
        if post:
            lim.append("Заблоковано не-GET ендпоінти (%d), вони автоматично не дозволяються: %s." % (len(post), ", ".join("%s [%s]" % (a["endpoint"], a["hint"]) for a in post[:4])))
        unsafe = (m.get("skipped") or {}).get("unsafe") or []
        if unsafe:
            lim.append("Не відкривались посилання, що змінюють стан (%d): їх у плані немає, перевіряти вручну на тестових даних." % len(unsafe))
        blocked = [p["path"] for p in self.pages if _own_blocked(p, m.get("base_url"))]
        if blocked:
            lim.append("Сторінки вантажать дані не-GET запитами свого домену, які обхід блокував (%s): їхній вміст невідомий." % ", ".join(blocked[:5]))
        if self.delta and self.delta.get("comparable") != "full":
            lim.append("Зміни рахувались неповно (%s): %s" % (self.delta.get("comparable"), self.delta.get("note") or "порівнювались лише спільні сторінки"))
        if not self.prev:
            lim.append("Попередньої карти нема: пріоритет за змінами не застосовувався.")
        gen = m.get("generated")
        if gen and self.now:
            try:
                age = dt.datetime.fromisoformat(self.now.replace("Z", "")) - dt.datetime.fromisoformat(str(gen).replace("Z", "")[:19])
                if age.total_seconds() > STALE_HOURS * 3600:
                    lim.append("Карта застаріла: зібрана %s." % gen)
            except ValueError:
                pass

    def _finish(self):
        max_cases = int(self.cfg.get("planner_max_cases", DEFAULT_MAX_CASES))
        per_page = int(self.cfg.get("planner_max_per_page", DEFAULT_MAX_PER_PAGE))
        order = lambda c: (PRIORITIES.index(c["priority"]), not c["changed"], CATEGORIES.index(c["category"]), c["page"], c["id"])  # noqa: E731
        ranked = sorted(self.cases.values(), key=order)
        kept, dropped, counter = [], [], {}
        for c in ranked:
            n = counter.get(c["page"], 0)
            if n >= per_page or len(kept) >= max_cases:
                dropped.append(c)
                continue
            counter[c["page"]] = n + 1
            kept.append(c)
        if dropped:
            self.limitations.append("Ліміт плану: %d сценаріїв відкинуто (planner_max_cases=%d, planner_max_per_page=%d). Найменш пріоритетні: %s." % (
                len(dropped), max_cases, per_page, ", ".join(c["id"] for c in dropped[-5:])))
        kept.sort(key=order)
        covered_pages = {c["page"] for c in kept}
        for p in self.pages:
            if p["path"] not in covered_pages and not any(x["path"] == p["path"] for x in self.no_tests):
                grp = next((g for g in self.covered if p["path"] in g["pages"]), None)
                if not grp:
                    self.no_tests.append({"path": p["path"], "reason": "сценаріїв не згенеровано (відкинуто лімітом або нічого перевіряти)"})
        by_p = {k: sum(1 for c in kept if c["priority"] == k) for k in PRIORITIES}
        by_c = {k: sum(1 for c in kept if c["category"] == k) for k in CATEGORIES if any(c["category"] == k for c in kept)}
        m = self.m
        return {
            "schema_version": SCHEMA_VERSION, "generated": self.now or dt.datetime.now().isoformat(timespec="seconds"),
            "project": self.project.get("name") or "", "base_url": m.get("base_url") or "",
            "site_map": {"crawl_id": m.get("crawl_id") or "", "generated": m.get("generated"), "authenticated": m.get("authenticated", False),
                         "complete": bool(m.get("complete")), "stop_reason": m.get("stop_reason") or "unknown", "pages": len(self.pages)},
            "limits": {"max_cases": max_cases, "max_per_page": per_page},
            "counts": {"total": len(kept), "by_priority": by_p, "by_category": by_c,
                       "manual_review": sum(1 for c in kept if c["execution_mode"] == "manual_review"),
                       "needs_human_review": sum(1 for c in kept if c["needs_human_review"]),
                       "deduplicated": self.dedup, "dropped_by_limit": len(dropped)},
            "cases": kept, "pages_without_tests": sorted(self.no_tests, key=lambda x: x["path"]), "covered_pages": self.covered,
            "limitations": self.limitations,
        }


def build_plan(site_map, prev_map=None, project=None, cfg=None, now=None):
    """Будує план із карти сайту. Чиста функція: без файлів, мережі та конфіденційних даних."""
    return _Builder(site_map, prev_map, project, cfg, now).run()


# ---------------------------------------------------------------- підсумок і збереження
def summary_md(plan, old_ids=None):
    c = plan["counts"]
    L = ["# План тестування: %s" % (plan["project"] or "—"), "",
         "Згенеровано: %s. Карта сайту: %d сторінок, обхід %s (%s), вхід: %s." % (
             plan["generated"], plan["site_map"]["pages"], "повний" if plan["site_map"]["complete"] else "неповний",
             plan["site_map"]["stop_reason"], plan["site_map"]["authenticated"]), "",
         "## Кількість", "- Усього сценаріїв: **%d**" % c["total"]]
    L += ["- %s: %d" % (k, c["by_priority"].get(k, 0)) for k in PRIORITIES]
    L.append("- За категоріями: " + (", ".join("%s %d" % (k, v) for k, v in c["by_category"].items()) or "—"))
    L.append("- Дублів відкинуто: %d; відкинуто лімітом: %d" % (c["deduplicated"], c["dropped_by_limit"]))
    if old_ids is not None:
        ids = {x["id"] for x in plan["cases"]}
        L.append("- Відносно минулого плану: нових %d, зниклих %d, незмінних %d" % (len(ids - old_ids), len(old_ids - ids), len(ids & old_ids)))
    L += ["", "## Сторінки без тестів"]
    L += ["- `%s`: %s" % (x["path"], x["reason"]) for x in plan["pages_without_tests"]] or ["- Усі сторінки мають сценарії."]
    if plan["covered_pages"]:
        L += ["", "## Однотипні сторінки (покриті представником)"]
        L += ["- `%s` покриває: %s" % (g["representative"], ", ".join("`%s`" % x for x in g["pages"][:8])) for g in plan["covered_pages"]]
    manual = [x for x in plan["cases"] if x["execution_mode"] == "manual_review"]
    L += ["", "## Потребують ручної перевірки (%d)" % len(manual)]
    L += ["- `%s` [%s] %s: %s" % (x["id"], x["priority"], x["title"], x["review_reasons"][0] if x["review_reasons"] else "") for x in manual] or ["- Немає."]
    unknown = [x for x in plan["cases"] if x["needs_human_review"] and x["execution_mode"] == "auto"]
    L += ["", "## Невідомі очікувані результати (%d кейсів)" % len(unknown)]
    L += ["- `%s` %s: %s" % (x["id"], x["title"], "; ".join(x["review_reasons"][:2])) for x in unknown[:25]] or ["- Немає."]
    if len(unknown) > 25:
        L.append("- … ще %d у test-plan.json" % (len(unknown) - 25))
    L += ["", "## Обмеження"] + ["- " + x for x in plan["limitations"]]
    return "\n".join(L) + "\n"


def _write(path, text):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def plan_paths(proj_dir):
    return os.path.join(proj_dir, PLAN_NAME), os.path.join(proj_dir, SUMMARY_NAME)


def load_plan(proj_dir):
    try:
        with open(plan_paths(proj_dir)[0], encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def plan_project(proj_dir, project=None, cfg=None, now=None):
    """Читає site-map.json (і site-map.prev.json), будує й перевіряє план, зберігає test-plan.json та test-plan-summary.md.
    Повертає (план, помилка). Некоректний план на диск не потрапляє."""
    m = explorer.load_map(proj_dir)
    if not m or not m.get("pages"):
        return None, "немає site-map.json (спершу має відпрацювати Site Explorer)"
    prev = None
    try:
        with open(os.path.join(proj_dir, explorer.PREV_NAME), encoding="utf-8") as f:
            prev = json.load(f)
    except (OSError, ValueError):
        pass
    plan = build_plan(m, prev, project, cfg, now or dt.datetime.now().isoformat(timespec="seconds"))
    errs = validate(plan)
    ids = [c["id"] for c in plan["cases"]]
    if len(ids) != len(set(ids)):
        errs.append("повторні id сценаріїв")
    if errs:
        return None, "план не пройшов перевірку схеми: " + "; ".join(errs[:5])
    old = load_plan(proj_dir)
    old_ids = {c["id"] for c in (old or {}).get("cases", [])} if old else None
    pj, ps = plan_paths(proj_dir)
    _write(pj, json.dumps(plan, ensure_ascii=False, indent=1) + "\n")
    _write(ps, summary_md(plan, old_ids))
    return plan, None


def prompt_block(plan, max_chars=6000, plan_file=PLAN_NAME):
    """Стислий блок для промпту агента (текст походить із сайту, тому в тому самому фенсі недовірених даних)."""
    if not plan or not plan.get("cases"):
        return ""
    c = plan["counts"]
    head = ["## План тестування (Test Planner)",
            "Це автоматично згенерований перелік сценаріїв із карти сайту. Виконай auto-кейси P0 і P1, потім P2 за наявності часу. "
            "У `test_cases` звіту став `plan_id` із цього переліку. Кейси `manual_review` НЕ виконуй: вони можуть змінити дані. "
            "Для очікувань зі статусом needs_human_review не вигадуй результат: опиши фактичну поведінку й додай питання в `questions`. "
            "Повні кроки, test_data та assertions: %s у папці проєкту." % plan_file, explorer.FENCE_OPEN]
    body = ["Сценаріїв %d (P0 %d, P1 %d, P2 %d, P3 %d), ручних %d, з невідомим очікуванням %d." % (
        c["total"], c["by_priority"].get("P0", 0), c["by_priority"].get("P1", 0), c["by_priority"].get("P2", 0), c["by_priority"].get("P3", 0),
        c["manual_review"], c["needs_human_review"])]
    for lim in plan["limitations"][:4]:
        body.append("Обмеження: " + explorer.sanitize(lim, 200))
    shown = 0
    for k in ("P0", "P1"):
        rows = [x for x in plan["cases"] if x["priority"] == k]
        if rows:
            body.append("")
            body.append("%s:" % k)
        for x in rows:
            flags = [f for f in ("ручний" if x["execution_mode"] == "manual_review" else "", "очікування невідоме" if x["needs_human_review"] else "",
                                 "змінена" if x["changed"] else "") if f]
            body.append("- %s %s [%s] %s%s" % (x["id"], explorer.sanitize(x["page"], 60), x["category"], explorer.sanitize(x["title"], 90),
                                              (" (%s)" % ", ".join(flags)) if flags else ""))
            shown += 1
    rest = c["total"] - shown
    if rest > 0:
        body.append("")
        body.append("Ще %d сценаріїв P2/P3 у %s." % (rest, plan_file))
    text = "\n".join(body)
    room = max_chars - len("\n".join(head)) - len(explorer.FENCE_CLOSE) - 40
    if len(text) > room:
        text = text[:max(room, 0)].rsplit("\n", 1)[0] + "\n… (скорочено, повний план у %s)" % plan_file
    return "\n".join(head) + "\n" + text + "\n" + explorer.FENCE_CLOSE
