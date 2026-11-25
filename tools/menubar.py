#!/usr/bin/env python3
"""Іконка QA-агента в верхній панелі macOS. Потрібен пакет rumps (ставить install.sh у .venv).

Статус береться з launchd (чи живий спостерігач) і з .running.json (чи йде перевірка зараз).
"""
import json
import os
import subprocess
import threading
import time

import rumps

import alerts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL = "com.qa-agent.watcher"
QA = os.path.join(ROOT, "bin", "qa")
RUNNING = os.path.join(ROOT, ".running.json")
# SF Symbols (macOS 11+): монохромні template-іконки, самі підлаштовуються під світлу/темну тему.
# (символ, текст-запасний варіант, якщо символу немає)
# Третій елемент — колір (RGB 0-1). Кольорові іконки не template: не міняються під тему, зате видно стан.
# Стиль macOS: монохромні template-іконки. Система сама робить їх білими на темній панелі й чорними на світлій.
# Стан читається за формою: око = стежить, перекреслене око = не працює, лупа з дугою = іде перевірка.
ICON_ON = ("eye", "QA ●", None)
ICON_OFF = ("eye.slash", "QA ○", None)


def label():
    return "QA"


def rasterize(size, draw, scale=2):
    """Малює в готову bitmap-картинку. Картинки з drawingHandler macOS перемальовує окремо на кожному
    моніторі, і на неактивних вони застрягали на старому кадрі; статична bitmap такого не має."""
    from AppKit import NSBitmapImageRep, NSGraphicsContext, NSImage, NSMakeSize
    px = int(size * scale)
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, px, px, 8, 4, True, False, "NSCalibratedRGBColorSpace", 0, 0)
    rep.setSize_(NSMakeSize(size, size))
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep))
    try:
        draw()
    finally:
        NSGraphicsContext.restoreGraphicsState()
    img = NSImage.alloc().initWithSize_(NSMakeSize(size, size))
    img.addRepresentation_(rep)
    return img


def fixed_canvas(img, size=16):
    """Кладе символ у квадрат фіксованого розміру, щоб усі іконки мали однакову ширину."""
    from AppKit import NSImage, NSMakeRect, NSMakeSize
    w, h = img.size().width, img.size().height
    k = min(1.0, size / max(w, h))
    w, h = w * k, h * k

    return rasterize(size, lambda: img.drawInRect_(NSMakeRect((size - w) / 2, (size - h) / 2, w, h)))


_spin_cache = {}
_sym_cache = {}


def spinner_image(ch, size=16):
    """Кадр спінера як template-картинка 16x16 — стоїть на місці іконки."""
    if ch not in _spin_cache:
        from AppKit import NSColor, NSFont, NSFontAttributeName, NSForegroundColorAttributeName, NSString
        attrs = {NSFontAttributeName: NSFont.systemFontOfSize_(size), NSForegroundColorAttributeName: NSColor.blackColor()}

        def draw():
            text = NSString.stringWithString_(ch)
            sz = text.sizeWithAttributes_(attrs)
            text.drawAtPoint_withAttributes_(((size - sz.width) / 2, (size - sz.height) / 2), attrs)
        img = rasterize(size, draw)
        img.setTemplate_(True)  # система сама фарбує під тему
        _spin_cache[ch] = img
    return _spin_cache[ch]


_busy_cache = {}
BUSY_FRAMES = 12


def busy_frame(i, size=16):
    """Анімація тестування: маленька синя лупа в колі, по якому біжить дуга (як індикатор прогресу)."""
    i %= BUSY_FRAMES
    if i not in _busy_cache:
        from AppKit import (NSBezierPath, NSColor, NSFontWeightBold, NSImage, NSImageSymbolConfiguration, NSMakePoint,
                            NSMakeRect)
        blue = NSColor.blackColor()  # колір не важливий: template-картинка бере лише форму (альфа-канал)
        glass = NSImage.imageWithSystemSymbolName_accessibilityDescription_("magnifyingglass", "QA")
        cfg = NSImageSymbolConfiguration.configurationWithPaletteColors_([blue]).configurationByApplyingConfiguration_(
            NSImageSymbolConfiguration.configurationWithPointSize_weight_(8, NSFontWeightBold))
        glass = glass.imageWithSymbolConfiguration_(cfg)
        gw, gh = glass.size().width, glass.size().height
        c = size / 2.0
        start = 90 - i * (360.0 / BUSY_FRAMES)

        def draw():
            track = NSBezierPath.bezierPathWithOvalInRect_(NSMakeRect(1.2, 1.2, size - 2.4, size - 2.4))
            track.setLineWidth_(1.4)
            blue.colorWithAlphaComponent_(0.25).set()
            track.stroke()
            arc = NSBezierPath.bezierPath()
            arc.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
                NSMakePoint(c, c), c - 1.2, start, start - 100, True)
            arc.setLineWidth_(1.8)
            arc.setLineCapStyle_(1)  # скруглені кінці
            blue.set()
            arc.stroke()
            glass.drawInRect_(NSMakeRect(c - gw / 2, c - gh / 2, gw, gh))
        img = rasterize(size, draw)
        img.setTemplate_(True)
        _busy_cache[i] = img
    return _busy_cache[i]


SPINNER = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"  # braille-спінер, крутиться на час перезапуску
ICON_BUSY = ("magnifyingglass", "QA ⟳", None)


def watcher_alive():
    r = subprocess.run(["launchctl", "print", "gui/%d/%s" % (os.getuid(), LABEL)],
                       capture_output=True, text=True)
    return r.returncode == 0 and "state = running" in r.stdout


def running_check():
    try:
        with open(RUNNING, encoding="utf-8") as f:
            d = json.load(f)
        os.kill(int(d["pid"]), 0)  # процес живий? інакше файл лишився після збою
        return d
    except (OSError, ValueError, KeyError):
        return None


def last_report():
    best, best_t = None, 0
    base = os.path.join(ROOT, "projects")
    for proj in os.listdir(base) if os.path.isdir(base) else []:
        pd = os.path.join(base, proj, "reports")
        for run in os.listdir(pd) if os.path.isdir(pd) else []:
            f = os.path.join(pd, run, "report.html")
            if os.path.isfile(f) and os.path.getmtime(f) > best_t:
                best, best_t = f, os.path.getmtime(f)
    return best


def symbol_image(name, desc, rgb=None):
    """Монохромний SF Symbol як template-картинка 16x16: macOS сам фарбує її під тему (біла на темній панелі)."""
    from AppKit import NSColor, NSFontWeightMedium, NSImage, NSImageSymbolConfiguration
    if not hasattr(NSImage, "imageWithSystemSymbolName_accessibilityDescription_"):
        return None
    img = NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, desc)
    if img is None:
        return None
    if hasattr(NSImageSymbolConfiguration, "configurationWithPaletteColors_"):  # macOS 12+
        cfg = NSImageSymbolConfiguration.configurationWithPaletteColors_([NSColor.blackColor()]).configurationByApplyingConfiguration_(
            NSImageSymbolConfiguration.configurationWithPointSize_weight_(13, NSFontWeightMedium))
        img = img.imageWithSymbolConfiguration_(cfg) or img
    out = fixed_canvas(img)
    out.setTemplate_(True)
    return out


class App(rumps.App):
    def set_icon(self, icon, tip=""):
        changed = icon != self._shown_icon
        self._shown_icon = icon
        name, fallback, rgb = icon
        item = getattr(self._nsapp, "nsstatusitem", None)
        key = (name, rgb)
        if key not in _sym_cache and item is not None:
            _sym_cache[key] = symbol_image(name, "QA", rgb)
        img = _sym_cache.get(key) if item is not None else None
        if img is not None:
            item.setLength_(-1)  # NSVariableStatusItemLength: без зайвих полів; ширина стабільна, бо вміст однаковий
            button = item.button()
            button.setImage_(img)
            from AppKit import NSFont, NSFontWeightMedium
            button.setFont_(NSFont.systemFontOfSize_weight_(12, NSFontWeightMedium))  # дрібніший шрифт — вужча кнопка
            button.setTitle_(label())
            button.setImageScaling_(0)  # NSImageScaleProportionallyDown: ніколи не вилазить за висоту панелі
            button.setImagePosition_(2)  # NSImageLeft: іконка зліва, текст QA справа
            button.setToolTip_(tip)
            button.setNeedsDisplay_(True)  # примусове перемалювання, у т.ч. на інших моніторах
        else:
            self.title = fallback
        self._shown = (icon, tip)
        if changed:
            self.force_redraw()

    def __init__(self):
        super().__init__("QA", title=ICON_OFF[1], quit_button=None)
        self._shown = None
        self._shown_icon = None
        self._wd = {}  # стан наглядача за спостерігачем
        self.pending = None  # текст, поки триває start/stop/restart
        self.status = rumps.MenuItem("…")
        self.menu = [
            self.status, None,
            rumps.MenuItem("Запустити спостерігача", callback=lambda _: self.control("start")),
            rumps.MenuItem("Зупинити спостерігача", callback=lambda _: self.control("stop")),
            rumps.MenuItem("Перезапустити", callback=lambda _: self.control("restart")),
            None,
            rumps.MenuItem("Відкрити останній звіт", callback=lambda _: self.qa("last")),
            rumps.MenuItem("Відкрити папку звітів", callback=lambda _: self.qa("reports")),
            rumps.MenuItem("Відкрити лог", callback=self.open_log),
            None,
            rumps.MenuItem("Вийти з меню", callback=rumps.quit_application),
        ]

        # перший статус одразу після старту, а не через 5 с (інакше мигає текстова заглушка)
        self.busy = False
        self._frame = 0
        self._spinning = False
        self._spin = rumps.Timer(self._tick, 0.1)  # спінер на час start/stop/restart
        self._boot = rumps.Timer(self._first, 0.1)
        self._boot.start()

    def force_redraw(self):
        """На неактивних моніторах macOS малює копію кнопки і оновлює її ліниво (там лишався спінер).
        Миттєве приховання/показ елемента змушує систему перемалювати його на всіх моніторах."""
        item = getattr(self._nsapp, "nsstatusitem", None)
        if item is None or not hasattr(item, "setVisible_"):
            return
        item.setVisible_(False)
        item.setVisible_(True)
        item.button().setNeedsDisplay_(True)

    def watchdog(self, alive):
        """Якщо спостерігач помер і його не зупиняли навмисно, пише в Telegram (раз) і потім повідомляє про відновлення.
        Працює, поки Mac не спить; про сон спостерігач повідомить сам після пробудження."""
        action = alerts.watchdog_step(self._wd, alive, os.path.exists(alerts.STOPPED_MARKER), bool(self.pending), time.time())
        text = {"alert": "🔴 Спостерігач QA-агента не працює вже понад 2 хв, пайплайни не перевіряються. "
                         "Перевір: <code>qa status</code>, запуск: <code>qa start</code>.",
                "recover": "🟢 Спостерігач QA-агента знову працює."}.get(action)
        if text:
            threading.Thread(target=alerts.send_telegram, args=(text,), daemon=True).start()

    def _start_spin(self):
        if not self._spinning:
            self._spinning = True
            self._spin.start()

    def _tick(self, _):
        if not (self.pending or self.busy):  # нічого не крутимо — повертаємо звичайну іконку
            self._spin.stop()
            self._spinning = False
            self._shown = None
            self.refresh(None)
            self.force_redraw()
            return
        self._frame += 1
        frame = SPINNER[self._frame % len(SPINNER)]
        item = getattr(self._nsapp, "nsstatusitem", None)
        if item is None:
            self.title = "QA %s" % frame
        elif self.pending:  # start/stop/restart: спінер замість іконки, текст не міняється
            item.button().setImage_(spinner_image(frame))
            item.button().setTitle_(label())
        else:  # тестування: лупа з дугою, що біжить по колу
            item.button().setImage_(busy_frame(self._frame))

    def _first(self, _):
        self._boot.stop()
        self.refresh(None)

    def qa(self, cmd):
        subprocess.Popen([QA, cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def control(self, cmd):
        """start/stop/restart з видимим станом: ⏳ в панелі, потім сповіщення про результат."""
        if self.pending:
            return
        doing, done, want = {
            "start": ("Запускаю…", "Спостерігач запущено", True),
            "stop": ("Зупиняю…", "Спостерігач зупинено", False),
            "restart": ("Перезапускаю…", "Спостерігач перезапущено", True),
        }[cmd]
        self.pending = doing
        self.status.title = doing
        self._frame = 0
        self._shown = None
        self._start_spin()

        def work():
            try:
                subprocess.run([QA, cmd], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
                if cmd == "restart":
                    time.sleep(2)  # дати launchd прибити старий процес
                for _ in range(30):  # чекаємо до 30 с, поки стан стане очікуваним
                    if watcher_alive() == want:
                        break
                    time.sleep(1)
                ok = watcher_alive() == want
            except Exception:
                ok = False
            self.pending = None
            rumps.notification("QA-агент", "", done if ok else "Не вдалося — дивись лог", sound=False)
            # інтерфейс оновить _tick у головному потоці (AppKit забороняє чіпати рядок меню з фонового)

        threading.Thread(target=work, daemon=True).start()

    def open_log(self, _):
        subprocess.Popen(["open", "-a", "Console", os.path.join(ROOT, "logs", "watcher.log")])

    @rumps.timer(5)
    def refresh(self, _):
        alive = watcher_alive()
        self.watchdog(alive)
        if self.pending:
            return
        if not alive:
            self.busy = False
            self.status.title = "Спостерігач не працює"
            self.set_icon(ICON_OFF, self.status.title)
            return
        run = running_check()
        self.busy = bool(run)
        if run:
            self.status.title = "Перевіряю %s (з %s)" % (run.get("project"), run.get("since", "")[11:16])
            item = getattr(self._nsapp, "nsstatusitem", None)
            if item is not None:  # іконку малює _tick (анімація), тут лише підказка
                item.button().setToolTip_(self.status.title)
                item.button().setTitle_(label())
            self._start_spin()
        else:
            self.status.title = "Спостерігач працює, чекаю на пайплайни"
            self.set_icon(ICON_ON, self.status.title)


if __name__ == "__main__":
    from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
    NSApplication.sharedApplication().setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # без іконки в Dock
    App().run()
