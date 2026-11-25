"""Оформлення профілю бота в Telegram: ім'я, опис (екран «Що вміє цей бот»), короткий опис, аватарка.
Застосовується лише коли тексти чи аватарка змінились (відбиток у .bot_profile.json), тож перезапуск не смикає API."""
import hashlib
import json
import os

NAME = "QA-агент"
SHORT = "Автоматично тестує dev-сайти після кожного пайплайна і присилає звіт з багами."
DESCRIPTION = (
    "🔎 QA-агент стежить за GitLab і після кожного успішного пайплайна сам тестує сайт у справжньому браузері.\n\n"
    "Що він робить:\n"
    "• шукає баги і перевіряє їх незалежним агентом\n"
    "• звіряє зміни з вимогами із задач Jira\n"
    "• ганяє регресійні автотести\n"
    "• присилає звіт у цей чат\n\n"
    "Натисни «Почати» і керуй усім кнопками."
)
LANGS = [None, "uk"]  # None — мова за замовчуванням для всіх


def fingerprint(avatar_path):
    h = hashlib.sha256(json.dumps([NAME, SHORT, DESCRIPTION], ensure_ascii=False).encode("utf-8"))
    if avatar_path and os.path.isfile(avatar_path):
        with open(avatar_path, "rb") as f:
            h.update(f.read())
    return h.hexdigest()


def apply(call, upload_photo, avatar_path, marker_path, log=print):
    """call(method, payload); upload_photo(path) завантажує аватарку (може кинути виняток). Повертає True, якщо щось змінено."""
    fp = fingerprint(avatar_path)
    try:
        with open(marker_path, encoding="utf-8") as f:
            if json.load(f).get("fingerprint") == fp:
                return False
    except (OSError, ValueError):
        pass
    for lang in LANGS:
        extra = {"language_code": lang} if lang else {}
        call("setMyName", dict(name=NAME, **extra))
        call("setMyShortDescription", dict(short_description=SHORT, **extra))
        call("setMyDescription", dict(description=DESCRIPTION, **extra))
    photo_ok = None
    if avatar_path and os.path.isfile(avatar_path):
        try:
            upload_photo(avatar_path)
            photo_ok = True
        except Exception as ex:
            photo_ok = False
            log("Аватарку API не прийняв (%s). Завантаж вручну: @BotFather → /setuserpic → %s" % (ex, avatar_path))
    with open(marker_path, "w", encoding="utf-8") as f:
        json.dump({"fingerprint": fp, "photo": photo_ok}, f)
    return True
