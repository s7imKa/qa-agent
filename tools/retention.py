"""Що зберігати, а що чистити: карта проєкту, шум Playwright і старі звіти. Лише стандартна бібліотека.

Агент вчиться лише з knowledge.md. Старі звіти йому не потрібні: вони для людини, тож їх можна обрізати.
"""
import glob
import json
import os
import re
import shutil

NOISE_GLOBS = ("page-*.yml", "console-*.log")  # автоматичні знімки Playwright, потрібні лише для налагодження


def normalize(line):
    """Для порівняння фактів: без маркера списку, регістру, зайвих пробілів і крапки в кінці."""
    s = re.sub(r"^\s*[-*]\s*", "", str(line)).strip().lower()
    return re.sub(r"\s+", " ", s).rstrip(".")


def new_lines(existing_text, lines):
    """Лишає лише ті рядки, яких ще нема в карті (і не повторюються між собою)."""
    seen = {normalize(l) for l in existing_text.splitlines() if l.strip()}
    out = []
    for l in lines:
        n = normalize(l)
        if n and n not in seen:
            seen.add(n)
            out.append(re.sub(r"^\s*[-*]\s*", "", str(l)).strip())  # без маркера: його додає запис у карту
    return out


def knowledge_for_prompt(text, head=3000, tail=12000):
    """Карта проєкту для промпту. Якщо вона виросла — беремо початок (основи, які писали вручну) і найновіше,
    а не лише хвіст: інакше найстаріші, фундаментальні факти мовчки випадали б."""
    if len(text) <= head + tail:
        return text
    return text[:head] + "\n\n[… середину карти пропущено, повна версія: knowledge.md …]\n\n" + text[-tail:]


def prune_run_noise(run_dir):
    n = 0
    for pat in NOISE_GLOBS:
        for f in (glob.glob(os.path.join(run_dir, "screenshots", pat))
                  + glob.glob(os.path.join(run_dir, "verify", "*", "screenshots", pat))):  # і з перевірок багів
            os.remove(f)
            n += 1
    return n


def _has_bugs(run_dir):
    try:
        with open(os.path.join(run_dir, "report.json"), encoding="utf-8") as f:
            return bool(json.load(f).get("bugs"))
    except (OSError, ValueError):
        return False


def prune_reports(reports_dir, keep=20, keep_with_bugs=60):
    """Лишає найновіші `keep` звітів, а звіти з багами — до `keep_with_bugs` (вони цінніші для історії).
    Повертає список видалених папок. Імена папок починаються з дати, тож сортування = за часом."""
    if not os.path.isdir(reports_dir):
        return []
    runs = sorted((d for d in os.listdir(reports_dir) if os.path.isdir(os.path.join(reports_dir, d))), reverse=True)
    removed = []
    for i, d in enumerate(runs):
        path = os.path.join(reports_dir, d)
        if i < keep or (i < keep_with_bugs and _has_bugs(path)):
            continue
        shutil.rmtree(path)
        removed.append(d)
    return removed


def dir_size(path):
    total = 0
    for base, _dirs, files in os.walk(path):
        total += sum(os.path.getsize(os.path.join(base, f)) for f in files if os.path.isfile(os.path.join(base, f)))
    return total


def bugfree_runs(reports_dir, keep_latest=3):
    """Прогони, які безпечно видалити: звіт існує, читається і в ньому 0 багів. Найновіші `keep_latest`
    не чіпаємо. Прогони без звіту (збій) не вважаємо безбаговими — там може бути claude.log для розбору."""
    if not os.path.isdir(reports_dir):
        return []
    runs = sorted((d for d in os.listdir(reports_dir) if os.path.isdir(os.path.join(reports_dir, d))), reverse=True)
    out = []
    for d in runs[keep_latest:]:
        path = os.path.join(reports_dir, d)
        try:
            with open(os.path.join(path, "report.json"), encoding="utf-8") as f:
                bugs = json.load(f).get("bugs")
        except (OSError, ValueError):
            continue
        if not bugs:
            out.append(d)
    return out


def plan_clean(projects_dir, names, keep=3):
    """[(проєкт, [прогони без багів], байтів)] — що видалила б чистка."""
    out = []
    for name in names:
        reports = os.path.join(projects_dir, name, "reports")
        victims = bugfree_runs(reports, keep)
        out.append((name, victims, sum(dir_size(os.path.join(reports, d)) for d in victims)))
    return out


def apply_clean(projects_dir, names, keep=3):
    """Видаляє безбагові прогони (план рахується наново — на момент натискання, а не показу) і шум у решті.
    Повертає (кількість видалених прогонів, звільнено байтів)."""
    count = freed = 0
    for name, victims, size in plan_clean(projects_dir, names, keep):
        reports = os.path.join(projects_dir, name, "reports")
        for d in victims:
            shutil.rmtree(os.path.join(reports, d))
        count += len(victims)
        freed += size
        for d in os.listdir(reports) if os.path.isdir(reports) else []:
            prune_run_noise(os.path.join(reports, d))
    return count, freed
