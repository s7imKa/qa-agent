"""Код проєкту для агента: безпечне розпакування архіву коміту лише для читання. Лише стандартна бібліотека.

Агент бачить не тільки diff, а й маршрути, валідацію, умови показу модалок. Секрети (.env, ключі) і важкий баласт
(node_modules, картинки, lock-файли) у розпакований код НЕ потрапляють.
"""
import fnmatch
import os
import shutil
import tarfile

EXCLUDE_DIRS = {"node_modules", ".git", "dist", "build", "vendor", "coverage", ".next", ".nuxt", ".venv", "venv",
                "__pycache__", "bower_components", ".idea", ".vscode", "target"}
EXCLUDE_GLOBS = ["*.png", "*.jpg", "*.jpeg", "*.gif", "*.webp", "*.ico", "*.bmp", "*.woff", "*.woff2", "*.ttf", "*.eot",
                 "*.otf", "*.mp4", "*.mov", "*.mp3", "*.zip", "*.gz", "*.tar", "*.7z", "*.rar", "*.pdf", "*.min.js",
                 "*.min.css", "*.map", "*.lock", "package-lock.json", "*.class", "*.jar", "*.so", "*.dll", "*.exe",
                 "*.sqlite", "*.db"]
# Файли, що можуть містити секрети: не розпаковуємо взагалі
SECRET_GLOBS = [".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "id_rsa*", "id_ed25519*",
                "credentials*", "secrets.*", "*.secret", "*.secrets", ".npmrc", ".netrc", "*.kdbx", "local.properties", "*.tfvars", "terraform.tfstate*"]
MARKER = ".qa-agent-sha"


def _match(name, globs):
    return any(fnmatch.fnmatch(name.lower(), g.lower()) for g in globs)


def classify(member_path, size, max_file_bytes):
    """'ok' або причина пропуску: 'dir' | 'secret' | 'excluded' | 'big'."""
    parts = [p for p in member_path.split("/") if p]
    if any(p in EXCLUDE_DIRS for p in parts[:-1]):
        return "dir"
    name = parts[-1] if parts else ""
    if _match(name, SECRET_GLOBS):
        return "secret"
    if _match(name, EXCLUDE_GLOBS):
        return "excluded"
    if size > max_file_bytes:
        return "big"
    return "ok"


def safe_extract(tar_path, dest, max_file_bytes=512 * 1024, max_total_bytes=300 * 1024 * 1024):
    """Розпаковує tar.gz у dest без першого каталогу архіву. Пропускає небезпечні шляхи (абсолютні, `..`),
    символічні посилання і все, що не звичайний файл. Повертає статистику."""
    stats = {"files": 0, "bytes": 0, "secret": 0, "excluded": 0, "big": 0, "dir": 0, "unsafe": 0}
    os.makedirs(dest, exist_ok=True)
    root = os.path.realpath(dest)
    with tarfile.open(tar_path, "r:*") as tar:
        for m in tar:
            if not m.isfile():  # каталоги створимо за потреби; посилання, пристрої, FIFO ігноруємо
                if not m.isdir():
                    stats["unsafe"] += 1
                continue
            rel = "/".join(m.name.split("/")[1:])  # прибрати кореневий каталог архіву
            if not rel:
                continue
            target = os.path.realpath(os.path.join(root, rel))
            if m.name.startswith("/") or ".." in rel.split("/") or not target.startswith(root + os.sep):
                stats["unsafe"] += 1
                continue
            verdict = classify(rel, m.size, max_file_bytes)
            if verdict != "ok":
                stats[verdict] += 1
                continue
            if stats["bytes"] + m.size > max_total_bytes:
                stats["big"] += 1
                continue
            os.makedirs(os.path.dirname(target), exist_ok=True)
            src = tar.extractfile(m)
            with open(target, "wb") as out:
                shutil.copyfileobj(src, out)
            stats["files"] += 1
            stats["bytes"] += m.size
    return stats


def prepare(code_dir, sha, download, **limits):
    """Код на коміті sha в code_dir. Якщо вже саме цей коміт — нічого не качаємо.
    download(path) має записати tar.gz у path. Повертає (code_dir, stats або None якщо з кешу)."""
    marker = os.path.join(code_dir, MARKER)
    try:
        with open(marker, encoding="utf-8") as f:
            if f.read().strip() == sha:
                return code_dir, None
    except OSError:
        pass
    tmp_dir, tmp_tar = code_dir + ".tmp", code_dir + ".tar.gz"
    shutil.rmtree(tmp_dir, ignore_errors=True)
    try:
        download(tmp_tar)
        stats = safe_extract(tmp_tar, tmp_dir, **limits)
        with open(os.path.join(tmp_dir, MARKER), "w", encoding="utf-8") as f:
            f.write(sha)
        shutil.rmtree(code_dir, ignore_errors=True)
        os.replace(tmp_dir, code_dir)
        return code_dir, stats
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        if os.path.exists(tmp_tar):
            os.remove(tmp_tar)


def top_level(code_dir, limit=30):
    try:
        names = sorted(n for n in os.listdir(code_dir) if n != MARKER)
    except OSError:
        return ""
    shown = [n + ("/" if os.path.isdir(os.path.join(code_dir, n)) else "") for n in names[:limit]]
    return ", ".join(shown) + (" …" if len(names) > limit else "")


def deny_rules(code_dir):
    """Додаткові deny-правила Claude для коду (на випадок, якщо секретний файл все ж потрапив)."""
    base = "/" + code_dir
    return ["Read(%s/**/%s)" % (base, g) for g in (".env*", "*.pem", "*.key", "id_rsa*", "credentials*", "secrets.*")]
