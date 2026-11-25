"""Локальні SPA-фікстури для тестів SPA Explorer: history-роутинг, hash-роутинг та Ext JS-подібна адмінка.
Кожна фікстура віддається з кореня власного сервера (127.0.0.1). Сервер веде журнал запитів, щоб тести бачили, що НЕ дійшло до нього."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HITS = []  # "METHOD /шлях" або "POST /шлях {тіло}"

COMMON_JS = """
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function api(url, opt) { window.__pending = (window.__pending || 0) + 1; try { const r = await fetch(url, opt); return await r.json(); } finally { window.__pending--; } }
"""

TABLE = "<table><thead><tr>%s</tr></thead><tbody>%s</tbody></table>"


def table_js():
    return """const tbl = (cols, rows) => '<table><thead><tr>' + cols.map((c) => '<th>' + c + '</th>').join('') + '</tr></thead><tbody>' + rows.map((r) => '<tr>' + r.map((c) => '<td>' + c + '</td>').join('') + '</tr>').join('') + '</tbody></table>';"""


HISTORY = """<!doctype html><html lang="uk"><head><meta charset="utf-8"><title>Hist SPA</title><meta name="viewport" content="width=device-width"></head><body>
<header><nav><a href="/orders" data-r>Замовлення</a><a href="/customers" data-r>Клієнти</a><a href="/create" data-r>Створити замовлення</a><a href="/logout" data-r>Вийти</a></nav></header>
<main id="view"><h1>Головна</h1></main>
<script>%s%s
const views = {
  '/': async () => '<h1>Головна</h1>',
  '/orders': async () => { document.getElementById('view').innerHTML = '<h1>Замовлення</h1><p>Завантаження…</p>'; const d = await api('/api/orders'); return '<h1>Замовлення</h1>' + tbl(['№', 'Сума'], d.map((x) => [x, 10])); },
  '/customers': async () => '<h1>Клієнти</h1><div role="tablist"><button role="tab" aria-selected="true" data-t="list">Список</button><button role="tab" aria-selected="false" data-t="hist">Історія</button></div><div id="tab">' + tbl(['Ім’я', 'Місто'], [['A', 'L']]) + '</div>',
};
async function render() { const v = views[location.pathname]; document.getElementById('view').innerHTML = v ? await v() : '<h1>404</h1>'; }
document.addEventListener('click', (e) => {
  const a = e.target.closest('a[data-r]'); if (a) { e.preventDefault(); history.pushState({}, '', a.getAttribute('href')); render(); return; }
  const t = e.target.closest('[role=tab]'); if (t) { document.querySelectorAll('[role=tab]').forEach((x) => x.setAttribute('aria-selected', x === t)); document.getElementById('tab').innerHTML = t.dataset.t === 'hist' ? tbl(['Дата', 'Подія'], [['1', 'x']]) : tbl(['Ім’я', 'Місто'], [['A', 'L']]); }
});
window.addEventListener('popstate', render); render();
</script></body></html>""" % (COMMON_JS, table_js())

HASH = """<!doctype html><html lang="uk"><head><meta charset="utf-8"><title>Hash SPA</title><meta name="viewport" content="width=device-width"></head><body>
<nav role="navigation"><a href="#/orders">Замовлення</a><a href="#/customers">Клієнти</a><a href="#/delete-all">Видалити все</a></nav>
<main id="view"><h1>Головна</h1></main>
<script>%s%s
async function render() {
  const r = location.hash.replace(/^#/, '') || '/';
  const el = document.getElementById('view');
  if (r === '/orders') { el.innerHTML = '<h1>Замовлення</h1><p>Завантаження…</p>'; const d = await api('/api/orders'); el.innerHTML = '<h1>Замовлення</h1>' + tbl(['№', 'Сума'], d.map((x) => [x, 10])); }
  else if (r === '/customers') el.innerHTML = '<h1>Клієнти</h1>' + tbl(['Ім’я'], [['A']]);
  else el.innerHTML = '<h1>Головна</h1>';
}
window.addEventListener('hashchange', render); render();
</script></body></html>""" % (COMMON_JS, table_js())

EXT = """<!doctype html><html lang="uk"><head><meta charset="utf-8"><title>DEV Ext NMS</title></head><body>
<div id="mask" class="x-mask" style="display:none;position:fixed;inset:0;background:#fff8">Завантаження…</div>
<div id="workSpaceID" style="display:none">
  <div id="menu">
    <a class="x-btn custom-button-maintab" role="button" tabindex="0" data-m="users"><span>Користувачі</span></a>
    <a class="x-btn custom-button-maintab" role="button" tabindex="0" data-m="equipment"><span>Обладнання</span></a>
    <a class="x-btn custom-button-maintab" role="button" tabindex="0" data-m="payments"><span>Система Оплат</span></a>
    <a class="x-btn custom-button-maintab" role="button" tabindex="0" data-m="reports"><span>Звіти</span></a>
    <a class="x-btn custom-button-maintab" role="button" tabindex="0" data-m="about"><span>Про систему</span></a>
    <a class="x-btn custom-button-maintab" role="button" tabindex="0" data-m="service" aria-haspopup="menu"><span>Сервіс</span></a>
    <a class="x-btn custom-button-maintab" role="button" tabindex="0" data-m="admin" style="display:none"><span>Адміністрування</span></a>
    <a class="x-btn custom-button-maintab" role="button" tabindex="0" data-m="logout"><span>Вийти</span></a>
  </div>
  <div id="workDesk"></div>
</div>
<div id="overlay"></div>
<script>%s%s
window.Ext = { isReady: true, Ajax: { isLoading: () => window.__pending > 0 } };
const mask = (on) => { document.getElementById('mask').style.display = on ? 'block' : 'none'; };
const grid = (cols, rows) => '<div class="x-grid" role="grid"><div role="row">' + cols.map((c) => '<div class="x-column-header" role="columnheader">' + c + '</div>').join('') + '</div>' + rows.map((r) => '<div role="row">' + r.map((c) => '<div>' + c + '</div>').join('') + '</div>').join('') + '</div>';
const toolbar = '<div class="x-toolbar"><a class="x-btn" role="button" data-act="create"><span>Створити угоду</span></a><a class="x-btn" role="button" data-act="del"><span>Видалити запис</span></a></div>';
const tabs = (a) => '<div class="x-tab-bar"><a class="x-tab ' + (a === 0 ? 'x-tab-active' : '') + '" role="tab" aria-selected="' + (a === 0) + '" data-i="0"><span>Пошук</span></a><a class="x-tab ' + (a === 1 ? 'x-tab-active' : '') + '" role="tab" aria-selected="' + (a === 1) + '" data-i="1"><span>Адмін. інформація</span></a></div>';
const desk = () => document.getElementById('workDesk');
async function load(name, cols, withTabs) {
  mask(true); const d = await api('/api/tbls/' + name); await sleep(350); mask(false);
  desk().innerHTML = '<div class="x-panel">' + (withTabs ? tabs(0) : '') + toolbar + '<div id="body">' + grid(cols, d.map((x) => [x, 'ok'])) + '</div></div>';
}
function closeOverlay() { document.getElementById('overlay').innerHTML = ''; }
document.addEventListener('keydown', (e) => { if (e.key === 'Escape') closeOverlay(); });
document.addEventListener('click', async (e) => {
  const t = e.target.closest('.x-tab');
  if (t) { document.querySelectorAll('.x-tab').forEach((x) => { const on = x === t; x.classList.toggle('x-tab-active', on); x.setAttribute('aria-selected', on); }); document.getElementById('body').innerHTML = t.dataset.i === '1' ? '<p>Адміністративна інформація</p>' + grid(['Поле', 'Значення'], [['a', 'b']]) : grid(['Логін', 'Статус'], [['u1', 'ok']]); return; }
  const act = e.target.closest('[data-act]');
  if (act) { await api('/api/billing_del_payment', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{}' }); return; }
  if (e.target.closest('.x-tool-close')) { closeOverlay(); return; }
  const b = e.target.closest('.custom-button-maintab'); if (!b) return;
  const m = b.dataset.m; closeOverlay();
  if (m === 'users') await load('users', ['Логін', 'Статус'], true);
  else if (m === 'equipment') await load('equipment', ['Модель', 'Порт'], false);
  else if (m === 'payments') await load('payments', ['Дата', 'Сума'], false);
  else if (m === 'reports') { mask(true); let d; try { d = await api('/api/reports/query', { method: 'POST', headers: { 'content-type': 'application/json' }, body: '{"q":"all"}' }); } catch (err) { d = null; } await sleep(300); mask(false); desk().innerHTML = d ? '<div class="x-panel">' + grid(['Звіт', 'Період'], d.map((x) => [x, 'M'])) + '</div>' : '<div class="x-panel"><p>Помилка завантаження</p></div>'; }
  else if (m === 'about') document.getElementById('overlay').innerHTML = '<div class="x-window" role="dialog" style="position:fixed;top:80px;left:80px;background:#fff;border:1px solid #000;padding:8px"><div class="x-window-header-title">Про систему</div><a class="x-tool-close" role="button" aria-label="Закрити" style="cursor:pointer">x</a><p>Версія 1</p></div>';
  else if (m === 'service') document.getElementById('overlay').innerHTML = '<div class="x-menu" role="menu"><a class="x-menu-item" role="menuitem">Налаштування</a><a class="x-menu-item" role="menuitem">Експорт даних</a></div>';
  else if (m === 'logout') await api('/api/auth/logout', { method: 'POST' });
});
(async () => { await api('/api/permissions'); await sleep(700); document.getElementById('workSpaceID').style.display = 'block'; })();
</script></body></html>""" % (COMMON_JS, table_js())


def make_handler(shell, mode):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body, ctype="text/html; charset=utf-8"):
            data = body if isinstance(body, bytes) else body.encode("utf-8")
            self.send_response(code)
            self.send_header("content-type", ctype)
            self.end_headers()
            self.wfile.write(data)

        def _json(self, obj, delay=0.0):
            time.sleep(delay)
            self._send(200, json.dumps(obj), "application/json")

        def do_GET(self):
            HITS.append("GET " + self.path)
            p = self.path.split("?")[0]
            if p == "/api/orders":
                return self._json(["O-1", "O-2", "O-3"], 0.4)
            if p == "/api/permissions":
                return self._json({"ok": True}, 0.3)
            if p.startswith("/api/tbls/"):
                return self._json(["r1", "r2", "r3"], 0.2)
            if p.startswith("/api/"):
                return self._json({})
            if mode == "history" or p == "/":
                return self._send(200, shell)  # history-роутинг: будь-який шлях віддає оболонку
            return self._send(404, "<h1>404</h1>")

        def do_POST(self):
            n = int(self.headers.get("content-length") or 0)
            body = self.rfile.read(n).decode("utf-8", "replace") if n else ""
            HITS.append("POST %s %s" % (self.path, body))
            if self.path == "/api/reports/query":
                return self._json(["Звіт-1", "Звіт-2"])
            return self._json({"ok": True})

        do_PUT = do_DELETE = do_PATCH = do_POST
    return H


def serve(shell, mode="root"):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(shell, mode))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]
