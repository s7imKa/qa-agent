"""Cost Control: облік часу й токенів кожного прогону, бюджети та попередження. Лише стандартна бібліотека.

Джерела даних:
  - час: таймери фаз у watcher (explorer, planner, asserter, validator, regression, claude, verify, automate);
  - токени: транскрипти Claude Code (~/.claude/projects/<slug каталогу>/*.jsonl): сума `message.usage` за вікно часу прогону. Читаємо ЛИШЕ
    лічильники й назви моделей, текст розмов не відкривається і не зберігається. Якщо формат інший чи папки нема, токени просто невідомі;
  - ліміт підписки: delta відсотків вікон 5 год і тиждень (tools/usage.py), як і раніше.
Журнал: cost-ledger.jsonl у корені (один рядок на прогін). Бюджети (0 чи відсутнє = вимкнено):
  cost_budget_daily_runs, cost_budget_daily_minutes, cost_budget_daily_tokens, cost_budget_weekly_tokens, cost_warn_percent (80),
  cost_enforce (true): автоматичні прогони зупиняються, коли будь-який бюджет вичерпано. Ручний запуск бюджетом не блокується.
Ціна: cost_prices = {"<модель>": {"input": 3, "output": 15, "cache_read": 0.3, "cache_write": 3.75}} у $ за мільйон токенів. Без цін показуємо лише токени.
"""
import datetime as dt
import glob
import json
import os
import re
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "cost-ledger.jsonl")
PHASES = ("explorer", "planner", "asserter", "validator", "regression", "claude", "verify", "automate")
_LOCK = threading.Lock()


class Phases:
    """Таймери фаз прогону. `PH.time("explorer", fn, *args)` викликає fn і додає тривалість, навіть якщо fn кинула виняток."""

    def __init__(self, clock=time.time):
        self.clock = clock
        self.t = {}

    def time(self, name, fn, *a, **kw):
        t0 = self.clock()
        try:
            return fn(*a, **kw)
        finally:
            self.add(name, self.clock() - t0)

    def add(self, name, seconds):
        self.t[name] = self.t.get(name, 0.0) + max(float(seconds), 0.0)

    def seconds(self):
        return {k: round(v, 1) for k, v in self.t.items() if v > 0}


# ---------------------------------------------------------------- токени
def claude_slug(path):
    """Claude Code називає папку транскриптів за каталогом запуску: усе, що не літера й не цифра, стає «-»."""
    return re.sub(r"[^A-Za-z0-9]", "-", os.path.abspath(path))


def _ts(value):
    try:
        return dt.datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def empty_tokens():
    return {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "messages": 0, "models": {}}


def tokens_in_window(cwd, since, until, home=None):
    """Токени за час [since, until] у транскриптах каталогу cwd і всіх його підкаталогів (верифікатор і автоматизатор мають власні cwd).
    Повертає словник чи None, якщо даних нема."""
    base = os.path.join(home or os.path.expanduser("~"), ".claude", "projects")
    slug = claude_slug(cwd)
    try:
        dirs = [os.path.join(base, d) for d in os.listdir(base) if d == slug or d.startswith(slug + "-")]
    except OSError:
        return None
    out, seen = empty_tokens(), set()
    for d in dirs:
        for path in glob.glob(os.path.join(d, "*.jsonl")):
            try:
                if os.path.getmtime(path) < since - 5:
                    continue
                with open(path, encoding="utf-8", errors="ignore") as f:
                    for line in f:
                        if '"usage"' not in line:
                            continue
                        try:
                            o = json.loads(line)
                        except ValueError:
                            continue
                        if o.get("type") != "assistant":
                            continue
                        ts = _ts(o.get("timestamp"))
                        msg = o.get("message") or {}
                        u = msg.get("usage") or {}
                        if ts is None or not (since - 1 <= ts <= until + 1) or not u:
                            continue
                        key = (msg.get("id"), o.get("requestId")) if msg.get("id") else o.get("uuid")
                        if key in seen:  # потоковий вивід дублює той самий запис
                            continue
                        seen.add(key)
                        c = {"input": int(u.get("input_tokens") or 0), "output": int(u.get("output_tokens") or 0),
                             "cache_read": int(u.get("cache_read_input_tokens") or 0), "cache_write": int(u.get("cache_creation_input_tokens") or 0)}
                        for k, v in c.items():
                            out[k] += v
                        out["messages"] += 1
                        m = out["models"].setdefault(str(msg.get("model") or "?")[:60], empty_tokens())
                        for k, v in c.items():
                            m[k] += v
                        m["messages"] += 1
            except OSError:
                continue
    for m in out["models"].values():
        m.pop("models", None)
    return out if out["messages"] else None


def total_tokens(t):
    """Токени «до оплати»: вхідні, вихідні та запис у кеш. Читання з кешу дешеве, тому окремо."""
    return (t.get("input", 0) + t.get("output", 0) + t.get("cache_write", 0)) if t else 0


def estimate_usd(tokens, prices):
    """Орієнтовна вартість за цінами з конфігу. None, якщо цін для жодної моделі нема."""
    if not tokens or not prices:
        return None
    total, any_price = 0.0, False
    for model, t in (tokens.get("models") or {}).items():
        p = prices.get(model) or next((v for k, v in prices.items() if k and k in model), None)
        if not p:
            continue
        any_price = True
        total += (t.get("input", 0) * p.get("input", 0) + t.get("output", 0) * p.get("output", 0) + t.get("cache_read", 0) * p.get("cache_read", 0)
                  + t.get("cache_write", 0) * p.get("cache_write", 0)) / 1e6
    return round(total, 4) if any_price else None


# ---------------------------------------------------------------- журнал
def record(entry, path=LEDGER):
    """Додає запис про прогін. Збій запису не повинен ламати прогін, тому помилки глушимо й повертаємо False."""
    row = dict(entry)
    row.setdefault("ts", dt.datetime.now().isoformat(timespec="seconds"))
    try:
        with _LOCK, open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False


def load(path=LEDGER, project=None, since=None):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(r, dict) or (project and r.get("project") != project):
                    continue
                if since and str(r.get("ts", "")) < since:
                    continue
                rows.append(r)
    except OSError:
        pass
    return rows


def _day(r):
    return str(r.get("ts", ""))[:10]


def summarize(rows):
    """Підсумки для дашборда й бюджетів: за днями, проєктами, фазами."""
    days, projects, phases = {}, {}, {}
    totals = {"runs": 0, "minutes": 0.0, "tokens": 0, "usd": 0.0, "usd_known": False}
    for r in rows:
        d = days.setdefault(_day(r), {"date": _day(r), "runs": 0, "minutes": 0.0, "tokens": 0})
        p = projects.setdefault(r.get("project") or "?", {"project": r.get("project"), "runs": 0, "minutes": 0.0, "tokens": 0})
        tk = total_tokens(r.get("tokens"))
        mins = float(r.get("minutes") or 0)
        for bucket in (d, p):
            bucket["runs"] += 1
            bucket["minutes"] += mins
            bucket["tokens"] += tk
        totals["runs"] += 1
        totals["minutes"] += mins
        totals["tokens"] += tk
        if r.get("usd") is not None:
            totals["usd"] += float(r["usd"])
            totals["usd_known"] = True
        for k, v in (r.get("phases") or {}).items():
            phases[k] = phases.get(k, 0.0) + float(v)
    totals["minutes"] = round(totals["minutes"], 1)
    totals["usd"] = round(totals["usd"], 4)
    for b in list(days.values()) + list(projects.values()):
        b["minutes"] = round(b["minutes"], 1)
    return {"totals": totals, "days": sorted(days.values(), key=lambda x: x["date"]), "projects": sorted(projects.values(), key=lambda x: -x["minutes"]),
            "phases": {k: round(v, 1) for k, v in sorted(phases.items(), key=lambda kv: -kv[1])}}


# ---------------------------------------------------------------- бюджети
def budget_status(cfg, rows, now=None):
    """level: ok | warn | stop. Порівнює використане сьогодні й за 7 днів із бюджетами з конфігу."""
    now = now or dt.datetime.now()
    today = now.strftime("%Y-%m-%d")
    week_from = (now - dt.timedelta(days=7)).isoformat(timespec="seconds")
    day = [r for r in rows if _day(r) == today]
    week = [r for r in rows if str(r.get("ts", "")) >= week_from]
    warn_pct = float(cfg.get("cost_warn_percent", 80))
    items = []

    def add(name, used, key, unit):
        limit = float(cfg.get(key) or 0)
        if limit <= 0:
            return
        pct = round(used / limit * 100, 1)
        items.append({"name": name, "key": key, "used": round(used, 1), "limit": limit, "pct": pct, "unit": unit,
                      "level": "stop" if pct >= 100 else "warn" if pct >= warn_pct else "ok"})
    add("Прогонів сьогодні", len(day), "cost_budget_daily_runs", "прогонів")
    add("Хвилин сьогодні", sum(float(r.get("minutes") or 0) for r in day), "cost_budget_daily_minutes", "хв")
    add("Токенів сьогодні", sum(total_tokens(r.get("tokens")) for r in day), "cost_budget_daily_tokens", "токенів")
    add("Токенів за 7 днів", sum(total_tokens(r.get("tokens")) for r in week), "cost_budget_weekly_tokens", "токенів")
    level = "stop" if any(i["level"] == "stop" for i in items) else "warn" if any(i["level"] == "warn" for i in items) else "ok"
    return {"level": level, "items": items,
            "reasons": ["%s: %s з %s %s (%s%%)" % (i["name"], i["used"], i["limit"], i["unit"], i["pct"]) for i in items if i["level"] != "ok"]}


def gate(cfg, rows=None, now=None):
    """Рішення для АВТОМАТИЧНОГО прогону: (дозволено, причина). Вимикається cost_enforce=false."""
    st = budget_status(cfg, rows if rows is not None else load(), now)
    if cfg.get("cost_enforce", True) and st["level"] == "stop":
        return False, "бюджет вичерпано: " + "; ".join(st["reasons"])
    return True, ""


def fmt_tokens(n):
    n = int(n or 0)
    return "%.1f млн" % (n / 1e6) if n >= 1e6 else "%.1f тис" % (n / 1e3) if n >= 1e4 else str(n)
