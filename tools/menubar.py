#!/usr/bin/env python3
"""Іконка QA-агента в верхній панелі macOS. Сама запускає watcher.py і показує його стан.

Запуск: .venv/bin/python tools/menubar.py   (потрібен пакет rumps)
Іконка: 👻 — чатує на dev, 👻🐛👻🐞💥 — іде перевірка, 😴 — watcher зупинено.
"""
import glob
import json
import os
import subprocess
import sys
import threading
import time

import rumps
from AppKit import NSApplication, NSApplicationActivationPolicyAccessory

from jokes import pick

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WATCHER = os.path.join(ROOT, "tools", "watcher.py")
RUNNING = os.path.join(ROOT, ".running.json")
LOG = os.path.join(ROOT, "logs", "watcher.log")
# привид чатує на баги · під час тесту ганяється за жуками · вимкнений агент спить
ICONS = {"on": ["👻"], "busy": ["👻", "🐛", "👻", "🐞", "💥"], "off": ["😴"]}


ICON_DIR = os.path.join(ROOT, "logs", "icons")


def icon_file(emoji):
    """PNG з емодзі для панелі. None, якщо не вдалося намалювати."""
    path = os.path.join(ICON_DIR, "-".join("%x" % ord(c) for c in emoji) + ".png")
    if os.path.isfile(path):
        return path
    try:
        from AppKit import (NSBitmapImageRep, NSFont, NSFontAttributeName, NSGraphicsContext, NSMakePoint,
                            NSPNGFileType, NSString)
        size = 64
        rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
            None, size, size, 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0)
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
        text = NSString.stringWithString_(emoji)
        attrs = {NSFontAttributeName: NSFont.systemFontOfSize_(52)}
        box = text.sizeWithAttributes_(attrs)
        text.drawAtPoint_withAttributes_(NSMakePoint((size - box.width) / 2, (size - box.height) / 2), attrs)
        NSGraphicsContext.restoreGraphicsState()
        os.makedirs(ICON_DIR, exist_ok=True)
        rep.representationUsingType_properties_(NSPNGFileType, None).writeToFile_atomically_(path, True)
        return path
    except Exception:
        return None


class App(rumps.App):
    def __init__(self):
        super().__init__("QA", title="QA", quit_button=None, template=False)
        self.proc = None
        self.frame = 0
        self.state = self.status = rumps.MenuItem("…")
        self.toggle = rumps.MenuItem("Зупинити", callback=self.on_toggle)
        self.menu = [self.status, None, self.toggle, rumps.MenuItem("Перезапустити", callback=self.on_restart), rumps.MenuItem("Відкрити останній звіт", callback=self.open_report),
                     rumps.MenuItem("Відкрити лог", callback=lambda _: subprocess.run(["open", LOG])), None,
                     rumps.MenuItem("Вийти", callback=self.on_quit)]
        self.start_watcher()
        self.timer = rumps.Timer(self.tick, 0.7)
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
        self.frame += 1
        icon = icon_file(ICONS[state][self.frame % len(ICONS[state])])
        if icon:
            if self.icon != icon:
                self.icon = icon
            self.title = None
        else:
            self.title = ICONS[state][0]
        self.status.title = "%s %s%s" % ("😴" if state == "off" else "👻", pick(state if state != "on" else "idle", int(time.time() // 60)),
                                          ": %s" % busy if state == "busy" else "")
        self.toggle.title = "Зупинити" if self.alive() else "Запустити"


if __name__ == "__main__":
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)
    App().run()
