"""Рішення команди «це не баг»: правила проєкту, які агент не повинен повторно заводити як баги.
Зберігаються в projects/<назва>/not_bugs.json і підставляються в промпт тестера."""
import datetime as dt
import os
import re

from store import load_state_file, save_json

FILE = "not_bugs.json"
MAX_IN_PROMPT = 40


def _path(proj_dir):
    return os.path.join(proj_dir, FILE)


def norm(text):
    return re.sub(r"\W+", " ", str(text or "").lower()).strip()


def load(proj_dir):
    data = load_state_file(_path(proj_dir), [])
    return data if isinstance(data, list) else []


def add(proj_dir, bug, note=""):
    """Додає правило за багом. Повторне натискання на той самий баг не дублює правило."""
    rules = load(proj_dir)
    key = norm(bug.get("title"))
    for r in rules:
        if norm(r.get("title")) == key:
            if note:
                r["note"] = note
            save_json(_path(proj_dir), rules)
            return r
    rule = {"title": bug.get("title") or "", "area": bug.get("area") or "", "url": bug.get("url") or "",
            "actual": bug.get("actual") or "", "note": note, "date": dt.date.today().isoformat()}
    rules.append(rule)
    save_json(_path(proj_dir), rules)
    return rule


def set_note(proj_dir, title, note):
    rules = load(proj_dir)
    for r in rules:
        if norm(r.get("title")) == norm(title):
            r["note"] = (r.get("note", "") + " " + note).strip() if r.get("note") else note
            save_json(_path(proj_dir), rules)
            return True
    return False


def filter_bugs(bugs, rules):
    """Баги, назва яких збігається з правилом, відкидаються. Повертає (залишені, відкинуті)."""
    titles = {norm(r.get("title")) for r in rules if r.get("title")}
    kept, dropped = [], []
    for b in bugs or []:
        (dropped if norm(b.get("title")) in titles else kept).append(b)
    return kept, dropped


def prompt_block(rules):
    if not rules:
        return ""
    lines = ["## Відомі особливості проєкту: це НЕ баги",
             "Команда підтвердила, що поведінка нижче задумана. Не заводь її як баг і не пиши в звіті, навіть якщо вона виглядає дивно. "
             "Якщо знайдена проблема схожа за суттю на пункт зі списку, теж пропусти її.",
             ""]
    for r in rules[-MAX_IN_PROMPT:]:
        line = "- %s" % r.get("title", "")
        if r.get("area"):
            line += " (%s)" % r["area"]
        if r.get("actual"):
            line += " — що спостерігається: %s" % " ".join(str(r["actual"]).split())[:200]
        if r.get("note"):
            line += " — чому так: %s" % " ".join(str(r["note"]).split())[:300]
        lines.append(line)
    lines.append("")
    return "\n".join(lines)
