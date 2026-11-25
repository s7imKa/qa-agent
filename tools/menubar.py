#!/usr/bin/env python3
"""Іконка QA-агента в верхній панелі macOS. Сама запускає watcher.py і показує його стан.

Запуск: .venv/bin/python tools/menubar.py   (потрібен пакет rumps)
Іконка: 👁 — стежить, 🔍 — іде перевірка, 👁/ — watcher зупинено.
"""
import glob
import json
import os
import subprocess
import sys
import threading

import rumps
from AppKit import NSApplication, NSApplicationActivationPolicyAccessory, NSImage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCHER = os.path.join(ROOT, "tools", "watcher.py")
RUNNING = os.path.join(ROOT, ".running.json")
LOG = os.path.join(ROOT, "logs", "watcher.log")
ICONS = {"on": "eye", "busy": "magnifyingglass", "off": "eye.slash"}


ICON_DIR = os.path.join(ROOT, "logs", "icons")


def icon_file(state):
    """PNG-іконка зі SF Symbol (template: система фарбує під тему). None, якщо не вдалося намалювати."""
    path = os.path.join(ICON_DIR, state + ".png")
    if os.path.isfile(path):
        return path
    try:
        from AppKit import NSBitmapImageRep, NSPNGFileType
        img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(ICONS[state], "QA")
        tiff = img.TIFFRepresentation()
        data = NSBitmapImageRep.imageRepWithData_(tiff).representationUsingType_properties_(NSPNGFileType, None)
        os.makedirs(ICON_DIR, exist_ok=True)
        data.writeToFile_atomically_(path, True)
        return path
    except Exception:
        return None


class App(rumps.App):
    def __init__(self):
        super().__init__("QA", title="QA", quit_button=None, template=True)
        self.proc = None
        self.state = self.status = rumps.MenuItem("…")
        self.toggle = rumps.MenuItem("Зупинити", callback=self.on_toggle)
        self.menu = [self.status, None, self.toggle, rumps.MenuItem("Перезапустити", callback=self.on_restart), rumps.MenuItem("Відкрити останній звіт", callback=self.open_report),
                     rumps.MenuItem("Відкрити лог", callback=lambda _: subprocess.run(["open", LOG])), None,
                     rumps.MenuItem("Вийти", callback=self.on_quit)]
        self.start_watcher()
        self.timer = rumps.Timer(self.tick, 2)
        self.timer.start()

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def start_watcher(self):
        subprocess.run(["pkill", "-f", WATCHER])  # забрати загублені копії: два watcher дають Telegram 409 Conflict
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        out = open(LOG, "ab")
        self.proc = subprocess.Popen([sys.executable, WATCHER], cwd=ROOT, stdout=out, stderr=out)

    def stop_watcher(self):
        if self.alive():
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if os.path.exists(RUNNING):
            os.remove(RUNNING)

    def on_toggle(self, _):
        self.stop_watcher() if self.alive() else self.start_watcher()
        self.tick(None)

    def on_restart(self, _):
        def work():  # не блокувати меню на час зупинки watcher
            self.stop_watcher()
            self.start_watcher()
        threading.Thread(target=work, daemon=True).start()

    def on_quit(self, _):
        self.stop_watcher()
        rumps.quit_application()

    def open_report(self, _):
        reports = glob.glob(os.path.join(ROOT, "projects", "*", "reports", "*", "report.md"))
        if reports:
            subprocess.run(["open", max(reports, key=os.path.getmtime)])
        else:
            rumps.notification("QA", "", "Звітів ще немає")

    def tick(self, _):
        busy = None
        try:
            with open(RUNNING, encoding="utf-8") as f:
                busy = json.load(f).get("project")
        except (OSError, ValueError):
            pass
        state = "busy" if self.alive() and busy else "on" if self.alive() else "off"
        icon = icon_file(state)
        if icon:
            if self.icon != icon:
                self.icon = icon
            self.title = None
        else:
            self.title = {"on": "QA ●", "busy": "QA ⏳", "off": "QA ○"}[state]
        self.status.title = {"on": "Стежить за dev", "busy": "Іде перевірка: %s" % busy, "off": "Зупинено"}[state]
        self.toggle.title = "Зупинити" if self.alive() else "Запустити"


if __name__ == "__main__":
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    App().run()
