"""Сповіщення в Telegram поза спостерігачем: наглядач за його смертю (його запускає іконка в меню). Лише stdlib."""
import json
import os
import ssl
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOPPED_MARKER = os.path.join(ROOT, ".stopped")  # ставить `qa stop`/`qa disable`: зупинка навмисна, тривоги не потрібно


def send_telegram(text, config_path=None, timeout=15):
    """Надсилає повідомлення в чат із config.json. Повертає True/False, нічого не піднімає."""
    try:
        with open(config_path or os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            cfg = json.load(f)
        token, chat = str(cfg.get("telegram_bot_token") or "").strip(), str(cfg.get("telegram_chat_id") or "").strip()
        if not token or not chat or "ВСТАВ" in token + chat:
            return False
        req = urllib.request.Request("https://api.telegram.org/bot%s/sendMessage" % token, method="POST",
                                     headers={"Content-Type": "application/json"},
                                     data=json.dumps({"chat_id": chat, "text": text, "parse_mode": "HTML"}).encode("utf-8"))
        with urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context()):
            return True
    except Exception:
        return False


def watchdog_step(st, alive, stopped_on_purpose, busy_control, now, after=120):
    """Автомат наглядача. st — словник стану ({"down_since", "alerted"}). Повертає "alert", "recover" або None.
    Тривога лише якщо спостерігач мертвий довше `after` секунд, а його не зупиняли навмисно і не перезапускають зараз."""
    if alive:
        was_alerted = st.get("alerted")
        st["down_since"], st["alerted"] = None, False
        return "recover" if was_alerted else None
    if stopped_on_purpose or busy_control:
        st["down_since"] = None
        return None
    if st.get("down_since") is None:
        st["down_since"] = now
        return None
    if not st.get("alerted") and now - st["down_since"] >= after:
        st["alerted"] = True
        return "alert"
    return None
