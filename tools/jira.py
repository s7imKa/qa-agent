"""Вимоги із задач Jira: номери задач із комітів -> текст задач для агента. Лише стандартна бібліотека.

Працює з Jira Cloud (email + API token) і Jira Server/Data Center (персональний токен, Bearer).
REST API v2: поле опису там звичайний текст, а не ADF-JSON, тож його читає і людина, і модель.
"""
import base64
import re
import urllib.parse

KEY_RE = re.compile(r"\b[A-Z][A-Z0-9_]+-\d+\b")
FIELDS = "summary,description,status,issuetype,priority,labels,parent,subtasks,issuelinks,comment,attachment,components,fixVersions"
MAX_DESC = 6000
MAX_COMMENTS = 10
MAX_COMMENT = 800


def resolve(cfg, project):
    """Налаштування Jira для проєкту: спільний розділ `jira` у корені config.json (необов'язковий, значення за
    замовчуванням) + розділ `jira` у самому проєкті, який перекриває його. Так різні проєкти можуть мати різні
    Jira, токени й префікси задач. Повертає словник або None, якщо для проєкту Jira не налаштована."""
    merged = dict((cfg or {}).get("jira") or {})
    merged.update((project or {}).get("jira") or {})
    return merged if enabled(merged) else None


def enabled(j):
    return bool(j and j.get("enabled", True) and j.get("url") and j.get("api_token") and "ВСТАВ" not in str(j.get("api_token")))


def extract_keys(texts, project_keys=None, limit=5):
    """Унікальні номери задач у порядку появи. project_keys (['UNOC']) відсікає хибні збіги на кшталт UTF-8."""
    allowed = {k.upper() for k in (project_keys or [])}
    out = []
    for t in texts:
        for k in KEY_RE.findall(str(t or "")):
            if allowed and k.split("-")[0] not in allowed:
                continue
            if k not in out:
                out.append(k)
    return out[:limit]


def headers(jira_cfg):
    if jira_cfg.get("auth") == "bearer" or not jira_cfg.get("email"):
        return {"Authorization": "Bearer %s" % jira_cfg["api_token"], "Accept": "application/json"}
    raw = ("%s:%s" % (jira_cfg["email"], jira_cfg["api_token"])).encode("utf-8")
    return {"Authorization": "Basic %s" % base64.b64encode(raw).decode("ascii"), "Accept": "application/json"}


def issue_url(jira_cfg, key):
    return "%s/rest/api/2/issue/%s?%s" % (jira_cfg["url"].rstrip("/"), urllib.parse.quote(key), urllib.parse.urlencode({"fields": FIELDS}))


def fetch_issue(jira_cfg, key, http_get):
    """http_get(url, headers) -> dict. Помилки (404, 401, мережа) піднімаються нагору — рішення за викликачем."""
    return http_get(issue_url(jira_cfg, key), headers(jira_cfg))


def _name(x):
    return (x or {}).get("name") or (x or {}).get("displayName") or ""


def _clip(text, n):
    text = str(text or "").strip()
    return text if len(text) <= n else text[:n].rstrip() + "… [обрізано]"


def format_issue(issue, base_url=""):
    f = issue.get("fields") or {}
    key = issue.get("key", "")
    L = ["# %s — %s" % (key, f.get("summary", "")), ""]
    meta = [("Тип", _name(f.get("issuetype"))), ("Статус", _name(f.get("status"))), ("Пріоритет", _name(f.get("priority"))),
            ("Мітки", ", ".join(f.get("labels") or [])), ("Компоненти", ", ".join(_name(c) for c in f.get("components") or [])),
            ("Версії", ", ".join(_name(v) for v in f.get("fixVersions") or []))]
    L.append(" · ".join("%s: %s" % (k, v) for k, v in meta if v))
    if base_url:
        L.append("Посилання: %s/browse/%s" % (base_url.rstrip("/"), key))
    parent = f.get("parent")
    if parent:
        L.append("Батьківська задача: %s — %s" % (parent.get("key"), (parent.get("fields") or {}).get("summary", "")))
    L += ["", "## Опис", "", _clip(f.get("description"), MAX_DESC) or "(порожньо)"]
    subs = f.get("subtasks") or []
    if subs:
        L += ["", "## Підзадачі"] + ["- %s [%s] %s" % (s.get("key"), _name((s.get("fields") or {}).get("status")),
                                                          (s.get("fields") or {}).get("summary", "")) for s in subs]
    links = f.get("issuelinks") or []
    if links:
        L += ["", "## Пов'язані задачі"]
        for ln in links:
            other, kind = (ln.get("outwardIssue"), (ln.get("type") or {}).get("outward")) if ln.get("outwardIssue") \
                else (ln.get("inwardIssue"), (ln.get("type") or {}).get("inward"))
            if other:
                L.append("- %s %s — %s" % (kind or "пов'язана", other.get("key"), (other.get("fields") or {}).get("summary", "")))
    comments = ((f.get("comment") or {}).get("comments") or [])[-MAX_COMMENTS:]
    if comments:
        L += ["", "## Коментарі (останні %d)" % len(comments)]
        for c in comments:
            L.append("- %s (%s): %s" % (_name(c.get("author")), str(c.get("created", ""))[:10], _clip(c.get("body"), MAX_COMMENT).replace("\n", " ")))
    att = [a.get("filename") for a in f.get("attachment") or [] if a.get("filename")]
    if att:
        L += ["", "Вкладення (лише назви): " + ", ".join(att)]
    return "\n".join(L) + "\n"


def collect(jira_cfg, keys, http_get, log=lambda *a: None):
    """Повертає (список markdown-описів, словник {ключ: помилка}). Недоступна задача не зупиняє решту."""
    docs, errors = [], {}
    for k in keys:
        try:
            docs.append(format_issue(fetch_issue(jira_cfg, k, http_get), jira_cfg["url"]))
        except Exception as ex:  # 404 (не задача), 401/403 (токен), мережа
            errors[k] = getattr(ex, "code", None) or str(ex)
            log("Jira: %s недоступна: %s" % (k, errors[k]))
    return docs, errors
