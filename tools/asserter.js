// Assertion Engine: виконує assertions із test-plan.json у браузері й перевіряє ФАКТИЧНИЙ результат.
// Рушій нічого не вигадує: перевіряє лише те, що описано в assertions кейса, і чесно розрізняє
//   failed (баг сайту), error (збій інфраструктури чи тесту), blocked (умови не виконані), passed.
//
// Безпека (див. guard.js): лише GET; вихід за домен і небезпечні маршрути скасовуються; кліки лише по посиланнях, заголовках
// таблиць, пагінації й контролю скидання фільтра, і лише якщо текст та адреса не схожі на видалення, оплату, публікацію, вихід.
// Секретів рушій не отримує: у cases.json лише plan_id, кроки й assertions.
//
// Запуск (із папки projects/<назва>/tests, де стоїть @playwright/test): node tools/asserter.js
// Змінні: BASE_URL, ASSERT_CASES, ASSERT_OUT, ASSERT_SHOTS, ASSERT_LOGS, ASSERT_STATE, ASSERT_ALLOWED_HOSTS, ASSERT_CASE_TIMEOUT_MS,
//         ASSERT_BUDGET_MS, ASSERT_NAV_TIMEOUT_MS, ASSERT_RETRIES, QA_BROWSER.
'use strict';
const fs = require('fs');
const path = require('path');
const { createRequire } = require('module');
const lib = require('./explorer_lib.js');
const { installGuard } = require('./guard.js');
const spa = require('./spa.js');

const req = createRequire(path.join(process.cwd(), 'noop.js'));
const BASE = process.env.BASE_URL;
const CASES = process.env.ASSERT_CASES;
const OUT = process.env.ASSERT_OUT;
const SHOTS = process.env.ASSERT_SHOTS;
const LOGS = process.env.ASSERT_LOGS;
const STATE = process.env.ASSERT_STATE && fs.existsSync(process.env.ASSERT_STATE) ? process.env.ASSERT_STATE : '';
const CASE_TIMEOUT = Number(process.env.ASSERT_CASE_TIMEOUT_MS || 45000);
const BUDGET = Number(process.env.ASSERT_BUDGET_MS || 600000);
const NAV_TIMEOUT = Number(process.env.ASSERT_NAV_TIMEOUT_MS || 20000);
const RETRIES = Number(process.env.ASSERT_RETRIES || 1);
const BROWSER = process.env.QA_BROWSER || 'chrome'; // chrome | chromium | firefox | webkit
const AXE_PATH = process.env.ASSERT_AXE_PATH || '';
const TRACE = process.env.ASSERT_TRACE === '1'; // Playwright trace лише для кейсів, що впали (великі файли, тому вимкнено за замовчуванням)
const TRACES = process.env.ASSERT_TRACES || '';
const REPEAT = Number(process.env.ASSERT_REPEAT || 0); // режим Bug Validator: кожен кейс виконується N разів у чистих контекстах, без повторів і без приховування падінь
const ACTION_TIMEOUT = 3000;
// Кнопки, якими дозволено закрити перекриваючий оверлей (cookie-банер): лише точний збіг тексту й лише всередині fixed-елемента.
const DISMISS_DEFAULT = ['зрозуміло', 'прийняти', 'прийняти все', 'прийняти всі', 'погоджуюсь', 'я погоджуюсь', 'закрити', 'accept', 'accept all', 'got it', 'ok', 'close', 'i agree'];
let DISMISS = DISMISS_DEFAULT;
try { DISMISS = DISMISS_DEFAULT.concat(JSON.parse(process.env.ASSERT_DISMISS || '[]').map((x) => String(x).toLowerCase())); } catch (e) { /* лишаємо типові */ }
const DESKTOP = { width: 1440, height: 900 };
const ID_RE = /^TP-[A-Z]{3}-[0-9a-f]{8}$/;
const clip = (s, n = 200) => lib.redactText(s, n);

// SPA-стани: кроки навігації з плану відтворюються кліками за тими самими правилами безпеки, що й в Explorer.
const lowerList = (name) => { try { return JSON.parse(process.env[name] || '[]').map((x) => String(x).toLowerCase()); } catch (e) { return []; } };
const SPA_ALLOW = lowerList('ASSERT_SPA_ALLOW');
const SPA_DENY = lowerList('ASSERT_SPA_DENY');
let POST_RULES = [];
try { POST_RULES = JSON.parse(process.env.ASSERT_POST_ALLOWLIST || '[]') || []; } catch (e) { POST_RULES = []; }

let allowed = [];
try { allowed = JSON.parse(process.env.ASSERT_ALLOWED_HOSTS || '[]'); } catch (e) { allowed = []; }
function inScope(url) {
  if (lib.sameScope(url, BASE)) return true;
  let host = '';
  try { host = new URL(url).hostname.toLowerCase(); } catch (e) { return false; }
  return allowed.some((a) => { a = String(a).toLowerCase(); return a.startsWith('*.') ? host.endsWith(a.slice(1)) && host !== a.slice(2) : host === a; });
}

const R = (status, expected, actual, o) => Object.assign({ status, expected, actual }, o || {});
const ok = (cond, expected, actual, o) => R(cond ? 'passed' : 'failed', expected, actual, o);
const notFound = (what) => R('failed', what, 'не знайдено або недоступний', { confidence: 'low',
  note: 'Елемент із site-map не знайдено: можлива зміна сайту або застарілий локатор' });
const blocked = (why) => R('blocked', null, null, { note: why });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// ---------------------------------------------------------------- допоміжне в сторінці
const PAGE = {
  tables: () => {
    const vis = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).display !== 'none';
    const clipT = (s) => String(s || '').replace(/\s+/g, ' ').trim().slice(0, 80);
    return [...document.querySelectorAll('table,[role=grid],[role=table]')].filter(vis).map((t) => {
      const rows = [...t.querySelectorAll('tbody tr,[role=row]')];
      return { columns: [...t.querySelectorAll('th,[role=columnheader]')].slice(0, 12).map((x) => clipT(x.innerText || x.getAttribute('aria-label'))).filter(Boolean),
        rows: rows.length, sig: rows.slice(0, 3).map((r) => clipT(r.innerText)).join('|') };
    });
  },
  // ---- візуальні перевірки (евристики: знижена впевненість, бо «зламану верстку» без людини надійно не визначити)
  broken_images: () => [...document.images].filter((i) => i.getClientRects().length > 0 && i.complete && i.naturalWidth === 0 && (i.currentSrc || i.src)).slice(0, 5).map((i) => (i.currentSrc || i.src).slice(0, 120)),
  clipped_text: () => {
    const out = [];
    for (const el of [...document.body.querySelectorAll('*')].slice(0, 4000)) {
      if (out.length >= 5) break;
      if (!el.getClientRects().length || el.children.length) continue; // лише текстові листки: каруселі й контейнери мають дочірні елементи
      const cs = getComputedStyle(el);
      const hidden = ['hidden', 'clip'].includes(cs.overflowX);
      const txt = (el.innerText || '').trim();
      if (hidden && txt && cs.textOverflow !== 'ellipsis' && el.clientWidth > 0 && el.scrollWidth > el.clientWidth + 2) {
        out.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + ': «' + txt.slice(0, 40) + '» (' + el.scrollWidth + ' проти ' + el.clientWidth + ')');
      }
    }
    return out;
  },
  overlaps: () => {
    const sel = 'button,a[href],input:not([type=hidden]),select,textarea,img,h1,h2,h3,h4,label,[role=button],[role=tab]';
    const els = [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length).slice(0, 500);
    const floating = (e) => { for (let p = e, i = 0; p && i < 4; p = p.parentElement, i++) { const c = getComputedStyle(p); if (['fixed', 'sticky', 'absolute'].includes(c.position) && c.zIndex !== 'auto') return true; } return false; };
    const rects = els.map((e) => ({ e, r: e.getBoundingClientRect(), f: floating(e) })).filter((o) => o.r.width * o.r.height >= 16 && !o.f);
    const name = (e) => e.tagName.toLowerCase() + (e.id ? '#' + e.id : '') + ((e.innerText || e.alt || '').trim() ? '«' + (e.innerText || e.alt).trim().slice(0, 20) + '»' : '');
    const out = [];
    for (let i = 0; i < rects.length && out.length < 5; i++) {
      for (let j = i + 1; j < rects.length && out.length < 5; j++) {
        const a = rects[i], b = rects[j];
        if (a.e.contains(b.e) || b.e.contains(a.e)) continue;
        const w = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left), h = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
        if (w > 2 && h > 2 && (w * h) / Math.min(a.r.width * a.r.height, b.r.width * b.r.height) > 0.3) out.push(name(a.e) + ' × ' + name(b.e));
      }
    }
    return out;
  },
  small_targets: () => {
    const sel = 'button,[role=button],[role=tab],input:not([type=hidden]):not([type=checkbox]):not([type=radio]),select,textarea,a[href]';
    const bad = [];
    for (const e of [...document.querySelectorAll(sel)].filter((x) => x.getClientRects().length).slice(0, 600)) {
      const r = e.getBoundingClientRect();
      const inline = e.tagName === 'A' && getComputedStyle(e).display === 'inline'; // посилання всередині тексту WCAG 2.2 виключає
      if (!inline && (r.width < 24 || r.height < 24)) bad.push(e.tagName.toLowerCase() + ((e.innerText || e.getAttribute('aria-label') || '').trim() ? '«' + (e.innerText || e.getAttribute('aria-label')).trim().slice(0, 20) + '»' : '') + ' ' + Math.round(r.width) + 'x' + Math.round(r.height));
    }
    return bad;
  },
  emptyState: () => {
    const vis = (el) => el.getClientRects().length > 0 && getComputedStyle(el).display !== 'none' && getComputedStyle(el).visibility !== 'hidden';
    const t = (document.body && document.body.innerText || '').slice(0, 20000);
    return /(нічого не знайдено|немає даних|даних немає|no results|no data|nothing found|нічого немає)/i.test(t) || [...document.querySelectorAll('[class*="empty" i]')].some(vis);
  },
  overflow: () => {
    const de = document.documentElement;
    return { scrollWidth: de.scrollWidth, clientWidth: de.clientWidth, over: de.scrollWidth - de.clientWidth };
  },
  outside: () => {
    const vw = document.documentElement.clientWidth;
    const bad = [];
    const clipped = (el) => {
      for (let p = el.parentElement; p && p !== document.body; p = p.parentElement) {
        const o = getComputedStyle(p).overflowX;
        if (['auto', 'scroll', 'hidden', 'clip'].includes(o)) { const r = p.getBoundingClientRect(); if (r.right <= vw + 1 && r.left >= -1) return true; }
      }
      return false;
    };
    for (const el of [...document.body.querySelectorAll('*')].slice(0, 3000)) {
      if (!el.getClientRects().length) continue;
      const r = el.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) continue;
      if ((r.right > vw + 1 || r.left < -1) && !clipped(el)) {
        bad.push(el.tagName.toLowerCase() + (el.id ? '#' + el.id : '') + (el.className && typeof el.className === 'string' ? '.' + el.className.trim().split(/\s+/)[0] : '') + ' (' + Math.round(r.left) + '..' + Math.round(r.right) + ')');
        if (bad.length >= 5) break;
      }
    }
    return { vw, bad };
  },
  forms: () => {
    const isField = (el) => !['hidden', 'submit', 'button', 'reset', 'image'].includes((el.getAttribute('type') || '').toLowerCase());
    return [...document.forms].map((f) => [...f.querySelectorAll('input,select,textarea')].filter(isField).map((el) => ({ name: el.getAttribute('name') || el.id || '', label: (el.getAttribute('aria-label') || el.getAttribute('placeholder') || '').trim() })));
  },
  buttons: () => [...document.querySelectorAll('button,[role=button],input[type=button],input[type=submit]')].filter((b) => b.getClientRects().length)
    .map((b) => String(b.innerText || b.value || b.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 80)).filter(Boolean),
};

// ---------------------------------------------------------------- виконання assertions
const curPath = (page) => { const u = lib.normalizeUrl(page.url(), BASE); if (!u) return page.url(); const x = new URL(u); return x.pathname + x.search + x.hash; };
const settle = (page) => page.waitForLoadState('networkidle', { timeout: 3000 }).catch(() => {});
// Селектор із плану → локатор. `#id` переписуємо на [id="..."]: у React-сайтів id на кшталт «:r1:» не є дійсним CSS-селектором.
const toSelector = (sel) => (/^#/.test(String(sel)) ? '[id="' + String(sel).slice(1).replace(/["\\]/g, '\\$&') + '"]' : String(sel));
const loc = (page, sel) => page.locator(toSelector(sel)).first();
// Після дії, що може запустити навігацію без кліку (зміна select, Enter у полі пошуку): чекаємо зміни адреси, а потім завантаження.
// Без цього networkidle спрацьовував ще до початку навігації, і наступний крок бачив сторінку посеред переходу.
async function afterAction(page, urlBefore) {
  await page.waitForURL((u) => u.toString() !== urlBefore, { timeout: 1500 }).catch(() => {});
  await page.waitForLoadState('domcontentloaded').catch(() => {});
  await settle(page);
}

async function textOf(l) { return String(await l.evaluate((el) => el.innerText || el.value || el.getAttribute('aria-label') || el.title || '')).replace(/\s+/g, ' ').trim(); }

// Клікаємо лише безпечне: текст не схожий на небезпечну дію, адреса в межах дозволеного й не «змінює стан».
async function safeToClick(l, opts) {
  const text = await textOf(l);
  const href = await l.evaluate((el) => el.href || '').catch(() => '');
  if (!opts || !opts.allowResetWord) { if (lib.dangerousText(text)) return { ok: false, why: 'текст «' + clip(text, 40) + '» схожий на небезпечну дію' }; }
  if (href) {
    if (!inScope(href)) return { ok: false, why: 'адреса поза дозволеним доменом' };
    const samePath = new URL(href).pathname === new URL(BASE).pathname || (opts && opts.samePathname && new URL(href).pathname === opts.samePathname);
    if (lib.unsafeWord(href) && !(opts && opts.allowResetWord && samePath)) return { ok: false, why: 'адреса «' + clip(lib.redactUrl(href), 60) + '» змінює стан' };
  }
  return { ok: true, text, href };
}

// Закриває оверлей (cookie-банер) лише дозволеною кнопкою з точним текстом, і лише якщо кнопка всередині fixed-елемента.
async function dismissOverlay(x) {
  const btns = x.page.locator('button,[role=button],a[role=button]');
  const n = Math.min(await btns.count(), 60);
  for (let i = 0; i < n; i++) {
    const b = btns.nth(i);
    if (!(await b.isVisible().catch(() => false))) continue;
    const t = (await textOf(b)).toLowerCase();
    if (!DISMISS.includes(t) || lib.dangerousText(t)) continue;
    if (!(await b.evaluate((el) => { for (let p = el; p; p = p.parentElement) { if (getComputedStyle(p).position === 'fixed') return true; } return false; }).catch(() => false))) continue;
    await b.click({ timeout: 2000 }).catch(() => {});
    await x.page.waitForTimeout(400);
    x.ev.steps.push('Закрито оверлей кнопкою «' + clip(t, 30) + '»');
    return t;
  }
  return null;
}

// Клік із обробкою оверлея (модалка, cookie-банер): Playwright чекає, поки елемент стане доступним, і впирається в таймаут.
// Спершу Escape, потім дозволена кнопка закриття, і лише тоді чесно blocked (а не «елемент не знайдено»).
async function click(l, x) {
  for (let i = 0; i < 3; i++) {
    try { return await l.click({ timeout: ACTION_TIMEOUT }); } catch (e) {
      if (e && e.name === 'TimeoutError' && /intercepts pointer events/.test(String(e.message))) {
        if (i === 0) { await x.page.keyboard.press('Escape'); await x.page.waitForTimeout(400); continue; }
        if (i === 1 && (await dismissOverlay(x))) continue;
        const m = /<([a-z0-9]+)[^>]*?class="([^"]{0,60})/i.exec(String(e.message));
        throw Object.assign(new Error('Клік перекрито оверлеєм' + (m ? ' (' + m[1] + ': ' + clip(m[2], 40) + ')' : '') + ': Escape і дозволені кнопки закриття не допомогли'), { blocked: true });
      }
      throw e;
    }
  }
}

async function findPager(page, kind) {
  const re = kind === 'next' ? /^(next|наступна|далі|вперед|›|»|>)$/i : /^(prev|previous|попередня|назад|‹|«|<)$/i;
  const css = kind === 'next' ? 'a[rel=next],[aria-label*="next" i],[aria-label*="наступ" i]' : 'a[rel=prev],[aria-label*="prev" i],[aria-label*="поперед" i]';
  const direct = page.locator(css).first();
  if (await direct.count()) return direct;
  const cands = page.locator('[class*="pagination" i] a,[class*="pagination" i] button,[class*="pager" i] a,[class*="paging" i] a,nav a,nav button');
  const n = Math.min(await cands.count(), 40);
  for (let i = 0; i < n; i++) { if (re.test((await textOf(cands.nth(i))).trim())) return cands.nth(i); }
  return null;
}

async function findResetControl(page) {
  const re = /(скинути|скинь|reset|очистити фільтр|clear filter|скасувати фільтр)/i;
  const cands = page.locator('[type=reset],button,a,input[type=button]');
  const n = Math.min(await cands.count(), 60);
  for (let i = 0; i < n; i++) {
    const c = cands.nth(i);
    if (!(await c.isVisible().catch(() => false))) continue;
    const t = await textOf(c);
    if ((re.test(t) || (await c.evaluate((el) => el.type === 'reset').catch(() => false))) && !/(видал|delete|remove|оплат|pay|logout|вийти|акаунт|account|парол|password)/i.test(t)) return c;
  }
  return null;
}

async function snapshot(page) {
  const tables = await page.evaluate(PAGE.tables);
  const selects = await page.evaluate(() => [...document.querySelectorAll('select')].filter((s) => s.getClientRects().length).map((s) => s.value));
  return { rows: tables[0] ? tables[0].rows : null, selects };
}

// Виконує перевірку за заданого розміру вікна й повертає розмір назад (адаптивність: desktop, tablet, mobile).
async function inViewport(x, vp, fn) {
  if (!vp) return fn();
  await x.page.setViewportSize({ width: vp.width, height: vp.height });
  await x.page.waitForTimeout(250);
  try { return await fn(); } finally { await x.page.setViewportSize(DESKTOP).catch(() => {}); }
}

let axeSource;
function loadAxe() {
  if (axeSource !== undefined) return axeSource;
  try { axeSource = fs.readFileSync(AXE_PATH || req.resolve('axe-core/axe.min.js'), 'utf-8'); } catch (e) { axeSource = ''; }
  return axeSource;
}

const EV = {
  async http_status(a, x) { return ok(x.navStatus === a.expected, a.expected, x.navStatus); },
  async url_path(a, x) {
    if (!Array.isArray(a.from_paths)) return ok(curPath(x.page) === a.expected, a.expected, curPath(x.page));
    const got = [];
    for (const f of a.from_paths) { await x.open(f); got.push(curPath(x.page)); }
    await x.enter();
    return ok(got.every((g) => g === a.expected), a.expected, got.length === 1 ? got[0] : got);
  },
  async url_path_not(a, x) { return ok(curPath(x.page) !== a.expected, 'не ' + a.expected, curPath(x.page)); },
  async title_non_empty(a, x) { const t = (await x.page.title()).trim(); return ok(t.length > 0, 'непорожній title', clip(t, 80) || '(порожній)'); },
  async h1_count(a, x) { const n = await x.page.evaluate(() => document.querySelectorAll('h1').length); return ok(n === a.expected, a.expected, n); },
  async html_lang(a, x) { const v = await x.page.evaluate(() => document.documentElement.lang); return ok(v === a.expected, a.expected, v || '(порожній)'); },
  async element_visible(a, x) { return ok(await loc(x.page, a.target).isVisible().catch(() => false), 'видимий ' + a.target, 'не видимий'); },
  async html_validity(a, x) {
    const l = loc(x.page, a.target);
    if (!(await l.count())) return notFound(a.target);
    if (a.value !== undefined) await l.fill(String(a.value), { timeout: ACTION_TIMEOUT });
    const v = await l.evaluate((el, f) => el.validity[f], a.flag);
    return ok(v === a.expected, a.flag + '=' + a.expected, a.flag + '=' + v, { note: 'без відправки форми' });
  },
  async readonly_blocks_edit(a, x) {
    const l = loc(x.page, a.target);
    if (!(await l.count())) return notFound(a.target);
    const before = await l.inputValue();
    const ro = await l.evaluate((el) => el.readOnly === true);
    await l.fill('qa-edit', { timeout: 1500 }).catch(() => {});
    const after = await l.inputValue();
    return ok(ro && before === after, 'readonly, значення не змінюється', 'readonly=' + ro + ', змінено=' + (before !== after));
  },
  async select_options_equal(a, x) {
    const l = loc(x.page, a.target);
    if (!(await l.count())) return notFound(a.target);
    const got = (await l.evaluate((el) => [...el.options].slice(0, 20).map((o) => o.value))).map((v) => lib.sanitizeText(v, 40));
    return ok(same(got, a.expected), a.expected, got);
  },
  async input_value_max_length(a, x) {
    const l = loc(x.page, a.target);
    if (!(await l.count())) return notFound(a.target);
    await l.fill('', { timeout: ACTION_TIMEOUT });
    await l.focus({ timeout: ACTION_TIMEOUT });
    await x.page.keyboard.type('A'.repeat(Math.min(a.expected + 5, 1100)));
    const n = (await l.inputValue()).length;
    await l.fill('', { timeout: ACTION_TIMEOUT });
    return ok(n === a.expected, 'довжина ' + a.expected, 'довжина ' + n, { note: 'введення з клавіатури, форму не відправлено' });
  },
  async nav_link_leads_to(a, x) {
    await x.enter();
    const idx = await x.page.evaluate((t) => [...document.querySelectorAll('a[href]')].findIndex((el) => el.getClientRects().length && String(el.innerText || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim().slice(0, 50) === t), lib.sanitizeText(a.text, 50));
    if (idx < 0) return notFound('посилання «' + a.text + '»');
    const link = x.page.locator('a[href]').nth(idx);
    const safe = await safeToClick(link);
    if (!safe.ok) return blocked('Клік пропущено: ' + safe.why);
    x.ev.lastNav = null;
    await click(link, x);
    await x.page.waitForLoadState('domcontentloaded').catch(() => {});
    await settle(x.page);
    const got = curPath(x.page);
    const st = x.ev.lastNav ? x.ev.lastNav.status : null;
    const okPath = got === a.expected && (a.status == null || st == null || st === a.status);
    await x.enter();
    return ok(okPath, a.expected + (a.status != null ? ' (статус ' + a.status + ')' : ''), got + (st != null ? ' (статус ' + st + ')' : ''));
  },
  async table_columns_equal(a, x) {
    const tables = await x.page.evaluate(PAGE.tables);
    const match = tables.some((t) => same(t.columns, a.expected));
    return ok(match, a.expected, tables.length ? tables.map((t) => t.columns) : 'таблиць немає');
  },
  async table_row_count_stable(a, x) {
    const t0 = (await x.page.evaluate(PAGE.tables))[0];
    if (!t0) return notFound('таблиця');
    if (a.action === 'sort') {
      const idx = t0.columns.indexOf(lib.sanitizeText(a.column, 80));
      const head = x.page.locator('table,[role=grid]').first().locator('th,[role=columnheader]').nth(Math.max(idx, 0));
      if (idx < 0 || !(await head.count())) return notFound('заголовок «' + a.column + '»');
      const safe = await safeToClick(head);
      if (!safe.ok) return blocked('Клік пропущено: ' + safe.why);
      await click(head, x);
      await settle(x.page);
      const t1 = (await x.page.evaluate(PAGE.tables))[0];
      return ok(!!t1 && t1.rows === t0.rows, 'рядків ' + t0.rows, 'рядків ' + (t1 ? t1.rows : 'таблиці немає'));
    }
    if (a.action === 'paginate') {
      const next = await findPager(x.page, 'next');
      if (!next) return notFound('кнопка «наступна сторінка»');
      for (const l of [next]) { const s = await safeToClick(l); if (!s.ok) return blocked('Клік пропущено: ' + s.why); }
      await click(next, x);
      await settle(x.page);
      const prev = await findPager(x.page, 'prev');
      if (!prev) return notFound('кнопка «попередня сторінка»');
      const s = await safeToClick(prev);
      if (!s.ok) return blocked('Клік пропущено: ' + s.why);
      await click(prev, x);
      await settle(x.page);
      const t1 = (await x.page.evaluate(PAGE.tables))[0];
      return ok(!!t1 && t1.rows === t0.rows && t1.sig === t0.sig, 'початковий вміст першої сторінки', t1 ? 'рядків ' + t1.rows + (t1.sig === t0.sig ? ', вміст збігається' : ', вміст відрізняється') : 'таблиці немає');
    }
    return R('error', null, null, { klass: 'test', note: 'assertion без параметра action (sort|paginate)' });
  },
  async reset_restores_baseline(a, x) {
    const base = await snapshot(x.page);
    const sel = x.page.locator('[class*="filter" i] select,[id*="filter" i] select,form[method="get" i] select,select').first();
    if (!(await sel.count()) || !(await sel.isVisible().catch(() => false))) return blocked('Контрол фільтра (select) не знайдено');
    const opts = await sel.evaluate((el) => [...el.options].map((o) => o.value));
    if (opts.length < 2) return blocked('У фільтрі менше двох варіантів');
    const form = await sel.evaluate((el) => (el.form ? el.form.method.toLowerCase() : 'get'));
    if (form !== 'get') return blocked('Фільтр у не-GET формі: застосування могло б змінити дані');
    const urlBefore = x.page.url();
    await sel.selectOption(opts[opts.length - 1], { timeout: ACTION_TIMEOUT });
    await afterAction(x.page, urlBefore);
    if (x.page.url() === urlBefore) {
      const apply = x.page.locator('form[method="get" i] button[type=submit],form[method="get" i] input[type=submit]').first();
      if (await apply.count()) {
        const t = await textOf(apply);
        if (/(застос|apply|filter|фільтр|знайти|find|search|пошук|показати|show)/i.test(t) && !lib.dangerousText(t)) { await click(apply, x); await settle(x.page); }
      }
    }
    const reset = await findResetControl(x.page);
    if (!reset) return blocked('Контрол скидання фільтра не знайдено');
    const safe = await safeToClick(reset, { allowResetWord: true, samePathname: new URL(x.page.url()).pathname });
    if (!safe.ok) return blocked('Клік пропущено: ' + safe.why);
    await click(reset, x);
    await settle(x.page);
    const after = await snapshot(x.page);
    return ok(same(base, after), 'рядків ' + base.rows + ', фільтри ' + JSON.stringify(base.selects), 'рядків ' + after.rows + ', фільтри ' + JSON.stringify(after.selects));
  },
  async empty_state_visible(a, x) {
    const td = x.c.test_data || {};
    if (!td.locator || td.query === undefined) return blocked('У плані немає локатора поля пошуку чи запиту');
    const l = loc(x.page, td.locator);
    if (!(await l.count())) return notFound(td.locator);
    const method = await l.evaluate((el) => (el.form ? el.form.method.toLowerCase() : 'get'));
    if (method !== 'get') return blocked('Пошук іде через не-GET форму: не виконується');
    const urlBefore = x.page.url();
    await l.fill(String(td.query), { timeout: ACTION_TIMEOUT });
    await l.press('Enter', { timeout: ACTION_TIMEOUT });
    await afterAction(x.page, urlBefore);
    const v = await x.page.evaluate(PAGE.emptyState);
    return ok(v === true, 'показано порожній стан', v ? 'показано' : 'не показано', { note: 'запит «' + clip(td.query, 40) + '»' });
  },
  async state_marker_visible(a, x) {
    const missing = [];
    for (const t of a.texts || []) {
      const l = x.page.getByText(String(t), { exact: true });
      const n = Math.min(await l.count(), 5);
      let seen = false;
      for (let i = 0; i < n && !seen; i++) seen = await l.nth(i).isVisible().catch(() => false);
      if (!seen) missing.push(t);
    }
    return ok(missing.length === 0, a.texts, missing.length ? 'не видно: ' + missing.join(', ') : 'усі маркери видно', missing.length && missing.length < (a.texts || []).length ? { confidence: 'low' } : undefined);
  },
  async form_count(a, x) { const n = await x.page.evaluate(() => document.forms.length); return ok(n === a.expected, a.expected, n); },
  async form_field_names(a, x) {
    const got = await x.page.evaluate(PAGE.forms);
    const miss = [];
    a.expected.forEach((names, i) => names.forEach((n) => { if (!(got[i] || []).some((f) => f.name === n || f.label === n)) miss.push('форма ' + i + ': ' + n); }));
    return ok(miss.length === 0, a.expected, miss.length ? 'немає: ' + miss.join(', ') : 'усі поля є');
  },
  async buttons_present(a, x) {
    const got = await x.page.evaluate(PAGE.buttons);
    const miss = a.expected.filter((t) => !got.includes(t));
    return ok(miss.length === 0, a.expected, miss.length ? 'немає: ' + miss.join(', ') : 'усі кнопки є');
  },
  // ---- адаптивність і візуальні перевірки
  async no_broken_images(a, x) { const bad = await inViewport(x, a.viewport, () => x.page.evaluate(PAGE.broken_images)); return ok(bad.length === 0, 'усі видимі зображення завантажені', bad.length ? bad : 'усі завантажені'); },
  async no_clipped_text(a, x) {
    const bad = await inViewport(x, a.viewport, () => x.page.evaluate(PAGE.clipped_text));
    return ok(bad.length === 0, 'текст не обрізається', bad.length ? bad : 'не обрізається', { confidence: 'low', note: 'евристика: текстові елементи з overflow:hidden без крапок' });
  },
  async no_overlapping_elements(a, x) {
    const bad = await inViewport(x, a.viewport, () => x.page.evaluate(PAGE.overlaps));
    return ok(bad.length === 0, 'інтерактивні елементи не накладаються', bad.length ? bad : 'не накладаються', { confidence: 'low', note: 'евристика: перетин >30% площі, без плаваючих шарів' });
  },
  async touch_targets(a, x) {
    const bad = await inViewport(x, a.viewport, () => x.page.evaluate(PAGE.small_targets));
    return ok(bad.length === 0, 'цілі натискання не менші за 24x24 px (WCAG 2.2, 2.5.8)', bad.length ? bad.slice(0, 5).concat(bad.length > 5 ? ['… ще ' + (bad.length - 5)] : []) : 'усі достатні', { confidence: 'low' });
  },
  // ---- доступність через axe-core
  async axe_no_violations(a, x) {
    const src = loadAxe();
    if (!src) return blocked('axe-core не встановлено: виконай `npm install axe-core` у projects/<проєкт>/tests (або ввімкни asserter_install_axe)');
    return inViewport(x, a.viewport, async () => {
      if (!(await x.page.evaluate(() => !!window.axe))) await x.page.evaluate(src);
      const tags = a.tags || ['wcag2a', 'wcag2aa'];
      const res = await x.page.evaluate(async (opts) => {
        const r = await window.axe.run(document, opts);
        return r.violations.map((v) => ({ id: v.id, impact: v.impact, help: v.help, nodes: v.nodes.length, targets: v.nodes.slice(0, 2).map((n) => n.target.join(' ').slice(0, 80)) }));
      }, { runOnly: { type: 'tag', values: tags }, resultTypes: ['violations'] });
      const order = ['minor', 'moderate', 'serious', 'critical'];
      const min = order.indexOf(a.impact_min || 'serious');
      const bad = res.filter((v) => order.indexOf(v.impact) >= min);
      const rest = res.length - bad.length;
      return ok(bad.length === 0, 'немає порушень ' + (a.impact_min || 'serious') + '+ (' + tags.join(', ') + ')',
        bad.length ? bad.slice(0, 5).map((v) => v.id + ' [' + v.impact + '] ×' + v.nodes + ': ' + clip(v.help, 60) + ' → ' + clip(v.targets.join(' | '), 80)) : 'немає',
        { note: rest ? 'менш серйозних порушень: ' + rest : undefined });
    });
  },
  // ---- API: перевіряємо запити, які сторінка робить сама (з її авторизацією), а не вигадуємо власні
  async api_observed(a, x) {
    await Promise.all(x.ev.apiPromises);
    const method = a.method || 'GET';
    const hits = x.ev.api.filter((smp) => smp.method === method && smp.endpoint === a.endpoint);
    if (!hits.length) return R('failed', method + ' ' + a.endpoint, 'запит не виконувався', { confidence: 'low', note: 'сторінка не зробила очікуваний запит: змінився API чи сценарій' });
    const smp = hits[hits.length - 1];
    const problems = [];
    if (a.status != null && smp.status !== a.status) problems.push('статус ' + smp.status + ' замість ' + a.status);
    if (a.content_type && smp.content_type !== a.content_type) problems.push('тип ' + (smp.content_type || '—') + ' замість ' + a.content_type);
    const missing = (a.json_keys || []).filter((k) => !(smp.json_keys || []).includes(k));
    if (missing.length) problems.push('немає полів: ' + missing.slice(0, 5).join(', '));
    if (a.max_ms && smp.ms > a.max_ms) problems.push('відповідь ' + smp.ms + ' мс, ліміт ' + a.max_ms);
    return ok(problems.length === 0, { request: method + ' ' + a.endpoint, status: a.status, json_keys: (a.json_keys || []).length }, problems.length ? problems : 'відповідає контракту');
  },
  // ---- стан
  async session_survives_reload(a, x) {
    await x.page.reload({ waitUntil: 'domcontentloaded', timeout: NAV_TIMEOUT });
    await settle(x.page);
    const wall = await x.page.evaluate(() => { const p = document.querySelector('input[type=password]'); return !!p && p.getClientRects().length > 0; });
    const inLogin = lib.isLoginPath(new URL(x.page.url()).pathname);
    return ok(!wall && !inLogin, 'сесія діє після перезавантаження', wall || inLogin ? 'екран входу' : 'сесія діє');
  },
  async state_scenario(a, x) {
    const problems = lib.scenarioProblems(a);
    if (problems.length) return R('error', null, null, { klass: 'test', note: 'некоректний сценарій: ' + problems.join('; ') });
    for (const [i, st] of a.steps.entries()) {
      const n = 'крок ' + (i + 1) + ' (' + st.action + ')';
      if (st.action === 'goto') { await x.open(st.path); x.ev.steps.push('Сценарій: ' + n); continue; }
      if (st.action === 'reload') { await x.page.reload({ waitUntil: 'domcontentloaded', timeout: NAV_TIMEOUT }); await settle(x.page); continue; }
      if (st.action === 'expect_url') { if (curPath(x.page) !== st.path) return R('failed', st.path, curPath(x.page), { note: n }); continue; }
      if (st.action === 'expect_storage') {
        const has = await x.page.evaluate((s) => (s.local ? window.localStorage.getItem(s.local) !== null : document.cookie.split(';').some((c) => c.trim().startsWith(s.cookie + '='))), st);
        if (!has) return R('failed', 'є ' + (st.local ? 'localStorage[' + st.local + ']' : 'cookie ' + st.cookie), 'немає', { note: n });
        continue;
      }
      if (st.action === 'expect_visible' || st.action === 'expect_hidden') {
        const l = x.page.getByText(String(st.text), { exact: true });
        let seen = false;
        for (let k = 0, c = Math.min(await l.count(), 5); k < c && !seen; k++) seen = await l.nth(k).isVisible().catch(() => false);
        if (seen !== (st.action === 'expect_visible')) return R('failed', (st.action === 'expect_visible' ? 'видно «' : 'не видно «') + st.text + '»', seen ? 'видно' : 'не видно', { note: n });
        continue;
      }
      if (st.action === 'click') { // клік лише безпечний: небезпечні назви потребують явного allow_texts проєкту, і сценарій не може це обійти
        const lt = String(st.text).toLowerCase();
        if (SPA_DENY.includes(lt) || (lib.spaMutatingText(st.text) && !SPA_ALLOW.includes(lt))) return blocked(n + ': текст «' + clip(st.text, 40) + '» заборонений політикою безпеки');
        const idx = await x.page.evaluate((t) => [...document.querySelectorAll('a,button,[role=button],[role=tab],[role=menuitem]')].findIndex((el) => el.getClientRects().length && String(el.innerText || el.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim() === t), st.text);
        if (idx < 0) return notFound(n + ': «' + st.text + '»');
        await click(x.page.locator('a,button,[role=button],[role=tab],[role=menuitem]').nth(idx), x);
        await settle(x.page);
      }
    }
    return ok(true, 'сценарій «' + clip(a.name, 40) + '» виконано', 'усі кроки пройдено');
  },
  async no_horizontal_overflow(a, x) {
    const vp = a.viewport || DESKTOP;
    await x.page.setViewportSize({ width: vp.width, height: vp.height });
    await x.page.waitForTimeout(250);
    const o = await x.page.evaluate(PAGE.overflow);
    await x.page.setViewportSize(DESKTOP);
    return ok(o.over <= 1, 'без горизонтального скролу при ' + vp.width + 'x' + vp.height, 'scrollWidth ' + o.scrollWidth + ' проти ' + o.clientWidth);
  },
  async elements_within_viewport(a, x) {
    const vp = a.viewport || DESKTOP;
    await x.page.setViewportSize({ width: vp.width, height: vp.height });
    await x.page.waitForTimeout(250);
    const o = await x.page.evaluate(PAGE.outside);
    await x.page.setViewportSize(DESKTOP);
    return ok(o.bad.length === 0, 'усі елементи в межах ' + vp.width + 'px', o.bad.length ? o.bad.map((b) => clip(b, 80)) : 'усі в межах');
  },
  async no_console_errors(a, x) {
    const errs = x.ev.consoleErrors();
    return ok(errs.length === (a.expected || 0), 'помилок консолі: ' + (a.expected || 0), errs.length ? errs.slice(0, 5) : 0);
  },
  async no_network_errors(a, x) {
    const errs = x.ev.networkErrors();
    return ok(errs.length === (a.expected || 0), 'мережевих помилок: ' + (a.expected || 0), errs.length ? errs.slice(0, 5) : 0);
  },
};
const LAST = new Set(['no_console_errors', 'no_network_errors']); // збираємо помилки після всіх дій кейса
// Ці assertions змінюють стан сторінки (ввід, сортування, пошук): наступна починає зі свіжо відкритої сторінки, щоб не залежати від попередньої.
const MUTATING = new Set(['session_survives_reload', 'state_scenario', 'html_validity', 'input_value_max_length', 'readonly_blocks_edit', 'table_row_count_stable', 'reset_restores_baseline', 'empty_state_visible']);

// ---------------------------------------------------------------- виконання кейса
function newEvidence() {
  const ev = { console: [], network: [], blocked: [], blockedNav: [], aborted: new Set(), blockedEndpoints: [], allowedPosts: [], steps: [], lastNav: null, navStatus: null, netlog: [], consoleAll: [], api: [], apiPromises: [] };
  ev.consoleErrors = () => (ev.blocked.length ? ev.console.filter((e) => !/ERR_FAILED|Failed to fetch|NetworkError|ERR_BLOCKED/i.test(e)) : ev.console);
  ev.networkErrors = () => ev.network;
  return ev;
}

const INFRA_RE = /(browser has been closed|context or browser has been closed|Target closed|Target page|crash|Protocol error|Browser closed)/i;

async function attemptCase(browser, c, attempt, remainingMs) {
  const started = new Date().toISOString();
  const t0 = Date.now();
  const ev = newEvidence();
  const out = { attempt, started, status: 'error', failure_class: 'infrastructure', failure_reason: '', assertions: [] };
  const ctx = await browser.newContext({ viewport: DESKTOP, storageState: c.requires_auth && STATE ? STATE : undefined, serviceWorkers: 'block' });
  if (TRACE) await ctx.tracing.start({ screenshots: true, snapshots: true }).catch(() => {});
  let page = null;
  const limit = Math.max(1000, Math.min(CASE_TIMEOUT, remainingMs));
  let timer;
  const timeout = new Promise((resolve) => { timer = setTimeout(() => resolve('timeout'), limit); });
  const work = (async () => {
    await installGuard(ctx, { inScope, navTimeout: NAV_TIMEOUT, sink: () => ev, cap: 10, postRules: POST_RULES, base: BASE });
    page = await ctx.newPage();
    page.on('console', (m) => { if (['error', 'warning'].includes(m.type()) && ev.consoleAll.length < 40) ev.consoleAll.push(m.type() + ': ' + clip(m.text(), 200)); if (m.type() === 'error' && ev.console.length < 50 && !lib.CONSOLE_NOISE.test(m.text())) ev.console.push(clip(m.text())); });
    page.on('pageerror', (e) => { if (ev.console.length < 50) ev.console.push('pageerror: ' + clip(e.message)); });
    page.on('response', (r) => {
      if (ev.netlog.length < 80) ev.netlog.push({ method: r.request().method(), status: r.status(), type: r.request().resourceType(), url: clip(lib.redactUrl(r.url()), 160) });
      ev.apiPromises.push(lib.apiSample(r, BASE).then((smp) => { if (smp) ev.api.push(smp); }).catch(() => {}));
      if (r.status() >= 400 && ev.network.length < 50) ev.network.push(r.status() + ' ' + r.request().method() + ' ' + clip(lib.redactUrl(r.url()), 160));
      if (r.request().isNavigationRequest() && r.frame() === page.mainFrame()) ev.lastNav = { status: r.status(), url: lib.redactUrl(r.url()) };
    });
    page.on('requestfailed', (r) => { if (ev.netlog.length < 80) ev.netlog.push({ method: r.method(), status: 0, type: r.resourceType(), url: clip(lib.redactUrl(r.url()), 160), failed: clip(r.failure() && r.failure().errorText, 40) }); if (!ev.aborted.has(r.url()) && ev.network.length < 50) ev.network.push('FAILED ' + r.method() + ' ' + clip(lib.redactUrl(r.url()), 160) + ' ' + clip(r.failure() && r.failure().errorText, 60)); });
    const entry = c.state && c.state.route ? c.state.route : c.page; // стан SPA відкривається з маршруту, а не з віртуального ключа page
    const tracker = spa.trackRequests(page, BASE);
    const replay = async (navPath) => {
      for (const step of navPath || []) {
        const lt = String(step.text || '').toLowerCase();
        if (SPA_DENY.includes(lt) || (lib.spaMutatingText(step.text) && !SPA_ALLOW.includes(lt))) throw Object.assign(new Error('Крок «' + clip(step.text, 40) + '» заборонений політикою безпеки'), { blocked: true });
        const loc = await spa.locateNav(page, step);
        if (!loc) throw Object.assign(new Error('Крок навігації «' + clip(step.text, 40) + '» не знайдено'), { stepMissing: true });
        await click(loc, { page, ev });
        await spa.waitStable(page, tracker, 10000);
        ev.steps.push('Перехід: «' + clip(step.text, 40) + '»');
      }
    };
    const open = async (p) => {
      if (typeof p !== 'string' || !p.startsWith('/')) { ev.steps.push('Відхилено некоректний page (очікується шлях, що починається з /)'); throw Object.assign(new Error('page має бути шляхом, що починається з /'), { testError: true }); }
      ev.steps.push('Відкриваю ' + lib.redactUrl(BASE.replace(/\/$/, '') + p));
      const resp = await page.goto(BASE.replace(/\/$/, '') + p, { waitUntil: 'domcontentloaded', timeout: NAV_TIMEOUT });
      if (p === entry && ev.navStatus === null) ev.navStatus = resp ? resp.status() : 0;
      await settle(page);
      ev.steps.push('Відкрито ' + lib.redactUrl(BASE.replace(/\/$/, '') + p));
    };
    try {
      await open(entry);
      if (c.state) { await spa.waitStable(page, tracker, 12000); await replay(c.state.nav_path); }
    } catch (e) {
      if (e && e.blocked) return Object.assign(out, { status: 'blocked', failure_class: 'policy', failure_reason: e.message });
      if (e && e.stepMissing) return Object.assign(out, { status: 'failed', failure_class: 'site', confidence: 'low', failure_reason: e.message + ': меню SPA змінилось або крок застарів',
        assertions: [{ type: 'spa_state_reached', status: 'failed', basis: 'site-map', expected: 'крок навігації є', actual: 'не знайдено', confidence: 'low', note: e.message }] });
      if (ev.blockedNav.length) return Object.assign(out, { status: 'blocked', failure_class: 'policy', failure_reason: 'Навігацію скасовано охоронцем: ' + ev.blockedNav.map((b) => b.why).join(', ') });
      const kind = lib.categorizeError(e.message, false);
      if (e.testError) return Object.assign(out, { status: 'error', failure_class: 'test', failure_reason: clip(e.message) });
      if (kind === 'download') return Object.assign(out, { status: 'blocked', failure_class: 'policy', failure_reason: 'Адреса віддає файл, а не сторінку' });
      if (kind === 'timeout' || kind === 'network' || INFRA_RE.test(e.message)) return Object.assign(out, { status: 'error', failure_class: 'infrastructure', failure_reason: kind + ': ' + clip(e.message, 160) + ' (збій середовища, це не доказ бага сайту)', retryable: true });
      return Object.assign(out, { status: 'error', failure_class: 'test', failure_reason: clip(e.message) });
    }
    const finalUrl = page.url();
    if (!inScope(finalUrl)) return Object.assign(out, { status: 'blocked', failure_class: 'policy', failure_reason: 'Сторінка завершилась поза дозволеним доменом' });
    if (c.requires_auth && !lib.isLoginPath(entry) && await page.evaluate(() => { const p = document.querySelector('input[type=password]'); return !!p && p.getClientRects().length > 0; })) {
      return Object.assign(out, { status: 'blocked', failure_class: 'precondition', failure_reason: 'Сторінку замінено екраном входу: сесія відсутня чи застаріла' });
    }
    const ordered = [...c.assertions.filter((a) => !LAST.has(a.type)), ...c.assertions.filter((a) => LAST.has(a.type))];
    const enter = async () => { await open(entry); if (c.state) { await spa.waitStable(page, tracker, 12000); await replay(c.state.nav_path); } };
    const x = { page, ev, c, navStatus: ev.navStatus, open, enter, dirty: false };
    for (const a of ordered) {
      let r;
      try {
        x.navStatus = ev.navStatus;
        if (x.dirty && MUTATING.has(a.type)) { await enter(); x.dirty = false; }
        if (!EV[a.type]) r = R('error', null, null, { klass: 'test', note: 'Тип assertion «' + a.type + '» рушій не підтримує' });
        else r = await EV[a.type](a, x);
      } catch (e) {
        if (INFRA_RE.test(String(e.message))) throw e;
        if (e && e.blocked) r = blocked(e.message);
        else if (e && e.name === 'TimeoutError') r = notFound(a.target || a.text || a.type);
        else r = R('error', null, null, { klass: 'test', note: clip(e.message, 200) });
      }
      if (MUTATING.has(a.type)) x.dirty = true;
      r.type = a.type;
      r.basis = a.basis;
      if (a.target) r.target = a.target;
      ev.steps.push('Перевірено ' + a.type + ': ' + r.status);
      out.assertions.push(r);
    }
    const bad = out.assertions.filter((r) => r.status !== 'passed');
    const err = bad.find((r) => r.status === 'error');
    const fail = bad.find((r) => r.status === 'failed');
    const blk = bad.find((r) => r.status === 'blocked');
    out.status = err ? 'error' : fail ? 'failed' : blk ? 'blocked' : 'passed';
    out.failure_class = err ? (err.klass || 'test') : fail ? 'site' : blk ? 'precondition' : '';
    out.confidence = fail && bad.every((r) => r.status !== 'failed' || r.confidence === 'low') ? 'low' : 'high';
    out.failure_reason = bad.slice(0, 3).map((r) => r.type + ': ' + (r.note && r.status !== 'failed' ? r.note : 'очікувалось ' + JSON.stringify(r.expected) + ', фактично ' + JSON.stringify(r.actual))).join('; ');
    return out;
  })();
  work.catch(() => {}); // якщо кейс уже завершено за таймаутом, його пізня помилка нікого не цікавить
  let res;
  try {
    res = await Promise.race([work, timeout]);
    if (res === 'timeout') {
      Object.assign(out, { status: 'error', failure_class: 'infrastructure', failure_reason: 'Кейс перевищив ліміт часу ' + limit + ' мс (це не доказ бага сайту)', retryable: true });
    } else res = out;
  } catch (e) {
    Object.assign(out, { status: 'error', failure_class: INFRA_RE.test(String(e.message)) ? 'infrastructure' : 'test', failure_reason: clip(e.message, 200), retryable: INFRA_RE.test(String(e.message)) });
  } finally {
    clearTimeout(timer);
    if (page && (out.status === 'failed' || out.status === 'error') && SHOTS && ID_RE.test(c.id)) {
      try { await Promise.race([page.screenshot({ path: path.join(SHOTS, c.id + '.png') }), new Promise((r) => setTimeout(r, 3000))]); out.screenshot = 'screenshots/' + c.id + '.png'; } catch (e) { /* сторінка вже закрита */ }
    }
    if (page && (out.status === 'failed' || out.status === 'error')) out.evidence = await collectEvidence(page, out, ev).catch(() => null);
    if (TRACE) {
      const keep = TRACES && (out.status === 'failed' || out.status === 'error') && ID_RE.test(c.id);
      await ctx.tracing.stop(keep ? { path: path.join(TRACES, c.id + '.zip') } : undefined).then(() => { if (keep) out.trace = 'traces/' + c.id + '.zip'; }).catch(() => {});
    }
    await ctx.close().catch(() => {});
  }
  out.finished = new Date().toISOString();
  out.duration_ms = Date.now() - t0;
  out.url_actual = page ? lib.redactUrl(page.url()) : '';
  out.console_errors = ev.consoleErrors().slice(0, 10);
  out.network_errors = ev.network.slice(0, 10);
  out.blocked_requests = ev.blocked.slice(0, 10);
  out.blocked_navigation = ev.blockedNav.slice(0, 5);
  out.steps_completed = ev.steps.slice(0, 40);
  return out;
}

// Evidence Collector: докази для кейса, що впав. URL, заголовок, viewport, HTML цільових елементів, мережевий журнал (HAR-lite), журнал консолі.
async function collectEvidence(page, out, ev) {
  const e = { url: lib.redactUrl(page.url()), viewport: page.viewportSize(), network_log: ev.netlog.slice(0, 80), console_log: ev.consoleAll.slice(0, 40), dom: [] };
  try { e.title = clip(await Promise.race([page.title(), new Promise((r) => setTimeout(() => r(''), 1000))]), 120); } catch (err) { e.title = ''; }
  for (const a of out.assertions || []) {
    if (a.status !== 'failed' || !a.target || e.dom.length >= 3) continue;
    try {
      const html = await Promise.race([loc(page, a.target).evaluate((el) => el.outerHTML), new Promise((r) => setTimeout(() => r(''), 1500))]);
      if (html) e.dom.push({ target: a.target, html: lib.redactText(html, 1500) });
    } catch (err) { /* елемента нема: це видно з assertion */ }
  }
  return e;
}

function writeAtomic(file, data) {
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(data, null, 1));
  fs.renameSync(tmp, file);
}

async function main() {
  if (!BASE || !CASES || !OUT) { console.error('Потрібні BASE_URL, ASSERT_CASES, ASSERT_OUT'); process.exit(2); }
  const cases = JSON.parse(fs.readFileSync(CASES, 'utf-8'));
  if (SHOTS) fs.mkdirSync(SHOTS, { recursive: true });
  if (TRACES && TRACE) fs.mkdirSync(TRACES, { recursive: true });
  if (LOGS) fs.mkdirSync(LOGS, { recursive: true });
  const started = Date.now();
  const results = [];
  let browser = null;
  let fatal = '';
  const save = (finished) => writeAtomic(OUT, { finished, fatal, started: new Date(started).toISOString(), cases: results });
  try {
    const pw = req('@playwright/test');
    const type = BROWSER === 'firefox' ? pw.firefox : BROWSER === 'webkit' ? pw.webkit : pw.chromium;
    let missing = false;
    try { missing = !fs.existsSync(type.executablePath()); } catch (e) { missing = true; }
    if (missing && (BROWSER === 'firefox' || BROWSER === 'webkit')) { // не встановлено: повідомляємо, нічого не ставимо мовчки
      fatal = 'browser_not_installed:' + BROWSER;
      throw new Error('Браузер ' + BROWSER + ' не встановлено: npx playwright install ' + BROWSER);
    }
    browser = await type.launch({ headless: true, channel: BROWSER === 'chrome' ? 'chrome' : undefined });
    for (const c of cases) {
      const remaining = BUDGET - (Date.now() - started);
      if (remaining <= 1000) { results.push({ plan_id: c.id, status: 'skipped', failure_class: 'budget', failure_reason: 'Вичерпано загальний бюджет часу', attempts: 0 }); continue; }
      if (!ID_RE.test(String(c.id))) { results.push({ plan_id: String(c.id).slice(0, 40), status: 'error', failure_class: 'test', failure_reason: 'Некоректний plan_id', attempts: 0 }); continue; }
      const log = { plan_id: c.id, attempts: [] };
      if (REPEAT > 0) { // режим Bug Validator: N незалежних запусків, жодних повторів і жодного приховування падінь
        for (let i = 1; i <= REPEAT; i++) {
          const r = await attemptCase(browser, c, i, BUDGET - (Date.now() - started));
          log.attempts.push(r);
        }
        if (LOGS) writeAtomic(path.join(LOGS, c.id + '.json'), log);
        results.push({ plan_id: c.id, status: 'repeat', repeats: log.attempts.map((r) => ({ attempt: r.attempt, status: r.status, failure_class: r.failure_class, failure_reason: r.failure_reason,
          failed_types: (r.assertions || []).filter((a) => a.status !== 'passed').map((a) => a.type), duration_ms: r.duration_ms, screenshot: r.screenshot || null, trace: r.trace || null })) });
        save(false);
        continue;
      }
      let res = null;
      for (let attempt = 1; attempt <= 1 + RETRIES; attempt++) {
        res = await attemptCase(browser, c, attempt, BUDGET - (Date.now() - started));
        log.attempts.push(res);
        // повторюємо лише технічні збої; невдалі assertions не перезапускаємо, щоб не приховати баг
        if (!(res.status === 'error' && res.failure_class === 'infrastructure' && res.retryable) || BUDGET - (Date.now() - started) <= 1000) break;
      }
      const final = Object.assign({}, res, { plan_id: c.id, attempts: log.attempts.length, attempt_history: log.attempts.map((a) => ({ attempt: a.attempt, status: a.status, failure_class: a.failure_class, failure_reason: a.failure_reason })) });
      delete final.retryable;
      delete final.evidence; // великі докази лежать лише в logs/<plan_id>.json
      if (LOGS) writeAtomic(path.join(LOGS, c.id + '.json'), log);
      results.push(final);
      save(false);
    }
  } catch (e) {
    fatal = fatal || clip(e && e.message || e, 300);
    console.error(e && e.stack || e);
  } finally {
    if (browser) await browser.close().catch(() => {});
    save(true);
  }
  if (fatal) process.exit(1);
}

main().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
