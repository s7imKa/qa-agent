"""Ліміт підписки Claude: скільки використано і коли скид. Лише стандартна бібліотека.

Дані беремо з події `rate_limit_event`, яку `claude -p --output-format stream-json --verbose` віддає на початку
будь-якого запиту (unifiedWindows.five_hour / seven_day: utilization 0..1, resetsAt, status). Окремого API чи
облікових даних для цього не потрібно: легкий запит haiku без інструментів коштує ~0,001$ і ~5 тис. токенів.
"""
import datetime as dt
import json
import os
import subprocess
import tempfile
import threading
import time

WINDOW_NAMES = {"five_hour": "5 год", "seven_day": "тиждень"}
_LOCK = threading.Lock()


def _pct(value):
    """utilization приходить часткою 0..1 (0.31 = 31%). Значення > 1 вважаємо відсотками."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return int(round(v * 100 if v <= 1 else min(v, 100)))


def normalize(info, now=None):
    windows = {}
    for name, w in (info.get("unifiedWindows") or {}).items():
        pct = _pct((w or {}).get("utilization"))
        if pct is not None:
            windows[name] = {"pct": pct, "resets_at": (w or {}).get("resetsAt"), "status": (w or {}).get("status") or info.get("status")}
    if not windows and info.get("rateLimitType"):  # запасний варіант: лише поточне вікно, без відсотка
        windows[info["rateLimitType"]] = {"pct": None, "resets_at": info.get("resetsAt"), "status": info.get("status")}
    return {"status": info.get("status"), "windows": windows, "fetched_at": now if now is not None else time.time()}


def parse_stream(text, now=None):
    """Остання подія rate_limit_event з виводу stream-json. None, якщо її немає."""
    found = None
    for line in str(text or "").splitlines():
        if '"rate_limit_event"' not in line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict) and ev.get("rate_limit_info"):
            found = ev["rate_limit_info"]
    return normalize(found, now) if found else None


def probe(claude, runner=subprocess.run, timeout=60):
    """Один легкий запит до Claude заради події з лімітом. None, якщо не вдалось."""
    cmd = [claude, "-p", "ok", "--output-format", "stream-json", "--verbose", "--model", "haiku", "--strict-mcp-config",
           "--mcp-config", '{"mcpServers":{}}', "--tools", "", "--no-session-persistence", "--disable-slash-commands"]
    try:
        r = runner(cmd, cwd=tempfile.gettempdir(), capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return parse_stream(r.stdout)


def get(cache_path, claude, max_age=180, runner=subprocess.run, now=None):
    """Свіжий знімок ліміту: з кешу, якщо не старший за max_age секунд, інакше новий запит."""
    now = now if now is not None else time.time()
    with _LOCK:
        try:
            with open(cache_path, encoding="utf-8") as f:
                cached = json.load(f)
            if max_age > 0 and now - cached.get("fetched_at", 0) <= max_age and cached.get("windows"):
                return cached
        except (OSError, ValueError):
            pass
        fresh = probe(claude, runner) if claude else None
        if fresh and fresh.get("windows"):
            fresh["fetched_at"] = now
            tmp = cache_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(fresh, f)
            os.replace(tmp, cache_path)
            return fresh
    return None


def level(pct):
    return "🟢" if pct is None or pct < 60 else "🟡" if pct < 85 else "🔴"


def when(ts, now=None):
    """Час скиду локально: HH:MM, а якщо не сьогодні, то ще й дата."""
    if not ts:
        return "?"
    d = dt.datetime.fromtimestamp(float(ts))
    today = dt.datetime.fromtimestamp(now if now is not None else time.time()).date()
    return d.strftime("%H:%M") if d.date() == today else d.strftime("%d.%m %H:%M")


def line(u, now=None):
    """Рядок для Telegram: «⚡ Ліміт Claude: 🟢 31% за 5 год (скид о 21:30) · тиждень 27%»."""
    if not u or not u.get("windows"):
        return ""
    w = u["windows"]
    five, week = w.get("five_hour"), w.get("seven_day")
    parts = []
    if five and five.get("pct") is not None:
        parts.append("%s <b>%d%%</b> за 5 год (скид о %s)" % (level(five["pct"]), five["pct"], when(five.get("resets_at"), now)))
    if week and week.get("pct") is not None:
        parts.append("%s %d%% за тиждень (скид %s)" % (level(week["pct"]), week["pct"], when(week.get("resets_at"), now)))
    return ("⚡ Ліміт Claude: " + " · ".join(parts)) if parts else ""


def is_blocked(u):
    """Ліміт уже вичерпано (будь-яке вікно відхиляє запити). Повертає ts скиду або None."""
    if not u:
        return None
    for w in (u.get("windows") or {}).values():
        if "reject" in str(w.get("status") or "").lower() or (w.get("pct") is not None and w["pct"] >= 100):
            return w.get("resets_at")
    return None


def pause_decision(u, cfg):
    """Чи відкласти автоматичний прогін: {"until": ts, "reason": "..."} або None.
    Поріг 5-годинного вікна usage_pause_percent (90), тижневого usage_pause_percent_week (95)."""
    if not u:
        return None
    blocked = is_blocked(u)
    if blocked:
        return {"until": blocked, "reason": "ліміт вичерпано"}
    w = u.get("windows") or {}
    for name, key, default in (("five_hour", "usage_pause_percent", 90), ("seven_day", "usage_pause_percent_week", 95)):
        cur = w.get(name) or {}
        limit = int(cfg.get(key, default))
        if limit and cur.get("pct") is not None and cur["pct"] >= limit:
            return {"until": cur.get("resets_at"), "reason": "використано %d%% за %s (поріг %d%%)" % (cur["pct"], WINDOW_NAMES[name], limit)}
    return None


def delta(before, after):
    """На скільки відсотків змінилось 5-годинне вікно (лише якщо це те саме вікно). None, якщо порівняти не можна."""
    try:
        b, a = before["windows"]["five_hour"], after["windows"]["five_hour"]
    except (KeyError, TypeError):
        return None
    if b.get("pct") is None or a.get("pct") is None or b.get("resets_at") != a.get("resets_at"):
        return None
    return {"from": b["pct"], "to": a["pct"], "spent": a["pct"] - b["pct"]}
