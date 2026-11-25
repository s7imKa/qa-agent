// Site Explorer: детермінований обхід сайту в браузері. Лише читає: відкриває сторінки через GET, нічого не клікає
// і не відправляє форми. Без LLM, тож не витрачає ліміт Claude.
//
// Захист від змін на сайті:
//  - усі запити, окрім GET/HEAD/OPTIONS, блокуються (їх список іде в blocked_requests);
//  - навігація (включно з редиректами) за межі домену чи на «небезпечну» адресу (logout, delete, ...) скасовується;
//  - сервіс-воркери вимкнено, щоб вони не обійшли блокування.
//
// Запуск (із папки projects/<назва>/tests, де стоїть @playwright/test):
//   BASE_URL=... EXPLORE_OUT=site-map.raw.json node /шлях/до/tools/explorer.js
// Змінні: BASE_URL, EXPLORE_OUT, EXPLORE_SEEDS (JSON-масив шляхів), EXPLORE_MAX_PAGES (40), EXPLORE_MAX_DEPTH (3),
//         EXPLORE_BUDGET_MS (300000), EXPLORE_STATE (шлях до storageState), QA_BROWSER (chrome|chromium).
'use strict';
const fs = require('fs');
const path = require('path');
const { createRequire } = require('module');
const lib = require('./explorer_lib.js');
const { installGuard } = require('./guard.js');
const spa = require('./spa.js');

const req = createRequire(path.join(process.cwd(), 'noop.js'));

const BASE = process.env.BASE_URL;
const OUT = process.env.EXPLORE_OUT || 'site-map.raw.json';
const MAX_PAGES = Number(process.env.EXPLORE_MAX_PAGES || 40);
const MAX_DEPTH = Number(process.env.EXPLORE_MAX_DEPTH || 3);
const BUDGET_MS = Number(process.env.EXPLORE_BUDGET_MS || 300000);
const NAV_TIMEOUT = Number(process.env.EXPLORE_NAV_TIMEOUT_MS || 20000);
const VARIANTS_PER_PATH = 3;
const EXAMPLES_PER_TEMPLATE = Number(process.env.EXPLORE_TEMPLATE_EXAMPLES || 2);
const CAP = { rawLinks: 2000, buttons: 60, forms: 20, fields: 40, headings: 12, errors: 10, tables: 10 };
const clip = lib.sanitizeText;
// SPA-режим вимкнений, поки його явно не ввімкнено (EXPLORE_SPA=1): він натискає елементи навігації.
const SPA_ON = process.env.EXPLORE_SPA === '1';
let SPA_CFG = {};
let POST_RULES = [];
try { SPA_CFG = JSON.parse(process.env.EXPLORE_SPA_CFG || '{}') || {}; } catch (e) { SPA_CFG = {}; }
try { POST_RULES = JSON.parse(process.env.EXPLORE_POST_ALLOWLIST || '[]') || []; } catch (e) { POST_RULES = []; }
const SPA_BUDGET_MS = Number(process.env.EXPLORE_SPA_BUDGET_MS || 120000);

// Виконується в сторінці. Значень полів не читає (там можуть бути паролі й персональні дані): лише чи є значення за замовчуванням.
function extract(caps) {
  const clipT = (s, n = 80) => String(s == null ? '' : s)
    .replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g, ' ').replace(/\s+/g, ' ').trim().slice(0, n);
  const vis = (el) => {
    if (!el.getClientRects().length) return false;
    const s = getComputedStyle(el);
    return s.visibility !== 'hidden' && s.display !== 'none' && parseFloat(s.opacity || '1') > 0;
  };
  const text = (el) => clipT(el.innerText || el.value || el.getAttribute('aria-label') || el.title || '');
  const label = (el) => {
    const aria = el.getAttribute('aria-label');
    if (aria) return clipT(aria);
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) return text(l); }
    const wrap = el.closest('label');
    if (wrap) return text(wrap);
    return clipT(el.getAttribute('placeholder') || '');
  };
  const sel = (el) => (el.id ? '#' + clipT(el.id, 40) : el.getAttribute('name') ? el.tagName.toLowerCase() + '[name="' + clipT(el.getAttribute('name'), 40) + '"]' : '');
  const field = (el) => {
    const type = (el.getAttribute('type') || (el.tagName === 'SELECT' ? 'select' : el.tagName === 'TEXTAREA' ? 'textarea' : 'text')).toLowerCase();
    const f = { tag: el.tagName.toLowerCase(), type, name: clipT(el.getAttribute('name') || el.id || '', 60), label: label(el),
      required: !!el.required || el.getAttribute('aria-required') === 'true', visible: vis(el), disabled: !!el.disabled,
      readonly: !!el.readOnly, selector: sel(el), has_default: type !== 'password' && !!el.value };
    for (const a of ['maxlength', 'minlength', 'pattern', 'min', 'max', 'step', 'autocomplete', 'inputmode', 'placeholder', 'accept']) {
      if (el.getAttribute(a)) f[a] = clipT(el.getAttribute(a), 60);
    }
    if (el.multiple) f.multiple = true;
    if (el.tagName === 'SELECT') {
      f.options_count = el.options.length;
      f.options = [...el.options].slice(0, 20).map((o) => ({ value: clipT(o.value, 40), text: clipT(o.text, 40) }));
    }
    return f;
  };
  const isField = (el) => !['hidden', 'submit', 'button', 'reset', 'image'].includes((el.getAttribute('type') || '').toLowerCase());
  const forms = [...document.forms].slice(0, caps.forms).map((fm) => ({
    action: clipT(fm.getAttribute('action') || '', 200), method: (fm.getAttribute('method') || 'get').toLowerCase().slice(0, 10), id: clipT(fm.id || '', 40),
    enctype: clipT(fm.enctype || '', 40), visible: vis(fm),
    fields: [...fm.querySelectorAll('input,select,textarea')].filter(isField).slice(0, caps.fields).map(field),
    submit: [...fm.querySelectorAll('button,input[type=submit]')].slice(0, 4).map(text).filter(Boolean),
  }));
  const loose = [...document.querySelectorAll('input,select,textarea')].filter((e) => !e.form && isField(e)).slice(0, caps.fields).map(field);
  const buttons = [...document.querySelectorAll('button,[role=button],input[type=button],input[type=submit]')].slice(0, caps.buttons)
    .map((b) => ({ text: text(b), type: clipT(b.getAttribute('type') || '', 20), disabled: !!b.disabled || b.getAttribute('aria-disabled') === 'true', inForm: !!b.form,
      visible: vis(b), controls: clipT(b.getAttribute('aria-controls') || '', 40),
      opens: b.getAttribute('aria-haspopup') === 'dialog' || b.dataset.toggle === 'modal' ? 'dialog' : b.getAttribute('aria-haspopup') || b.hasAttribute('aria-expanded') ? 'menu' : '' }))
    .filter((b) => b.text);
  const zone = (a) => (a.closest('footer,[role=contentinfo]') ? 'footer' : a.closest('nav,[role=navigation],header,[role=banner],aside') ? 'nav' : 'content');
  const links = [...document.querySelectorAll('a[href]')].slice(0, caps.rawLinks).map((a) => ({ href: a.href, text: text(a), zone: zone(a), visible: vis(a) }));
  const headings = [...document.querySelectorAll('h1,h2,h3')].slice(0, caps.headings).map((h) => ({ level: h.tagName.toLowerCase(), text: text(h) })).filter((h) => h.text);
  const tables = [...document.querySelectorAll('table,[role=grid],[role=table]')].filter(vis).slice(0, caps.tables).map((t) => ({
    columns: [...t.querySelectorAll('th,[role=columnheader]')].slice(0, 12).map(text).filter(Boolean),
    rows: t.querySelectorAll('tbody tr,[role=row]').length, sortable: !!t.querySelector('[aria-sort],th button,th a'),
  }));
  const countVis = (css) => [...document.querySelectorAll(css)].filter(vis).length;
  const bodyText = (document.body && document.body.innerText || '').slice(0, 20000);
  const framework = window.Ext ? 'extjs' : document.getElementById('__next') ? 'next' : document.getElementById('root') ? 'react'
    : document.querySelector('[ng-version]') ? 'angular' : document.getElementById('app') ? 'vue' : '';
  return { title: clipT(document.title || '', 120), lang: clipT(document.documentElement.lang || '', 10), h1: document.querySelectorAll('h1').length,
    headings, links, buttons, forms, loose_fields: loose, tables, framework,
    pagination: !!document.querySelector('nav[aria-label*="agination" i],.pagination,[class*="pagination" i],[class*="pager" i],[class*="paging" i],a[rel=next]'),
    search: countVis('input[type=search],[role=search] input,input[name*="search" i],input[name=q],input[placeholder*="пошук" i],input[placeholder*="search" i]'),
    filters: countVis('[class*="filter" i] select,[class*="filter" i] input,[id*="filter" i] select,[id*="filter" i] input,[data-filter] input,[data-filter] select'),
    empty_state: /(нічого не знайдено|немає даних|даних немає|no results|no data|nothing found|нічого немає)/i.test(bodyText) || !!document.querySelector('[class*="empty" i]'),
    viewport_meta: !!document.querySelector('meta[name="viewport"]'),
    has_password: !!document.querySelector('input[type=password]'), has_file_input: !!document.querySelector('input[type=file]'),
    has_card_field: !!document.querySelector('[autocomplete^="cc-"]'),
    iframes: document.querySelectorAll('iframe').length, dialogs: document.querySelectorAll('dialog,[role=dialog]').length };
}

function writeAtomic(file, data) {
  const tmp = file + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(data, null, 1));
  fs.renameSync(tmp, file);
}

async function main() {
  if (!BASE) { console.error('BASE_URL не задано'); process.exit(2); }
  const { chromium } = req('@playwright/test');
  const started = Date.now();
  const crawlId = started.toString(36) + Math.random().toString(36).slice(2, 6);
  const stateFile = process.env.EXPLORE_STATE && fs.existsSync(process.env.EXPLORE_STATE) ? process.env.EXPLORE_STATE : undefined;
  let authState = stateFile ? 'ok' : 'none';

  let seeds = ['/'];
  try { const s = JSON.parse(process.env.EXPLORE_SEEDS || '[]'); if (Array.isArray(s) && s.length) seeds = ['/', ...s]; } catch (e) { /* беремо '/' */ }

  const variantGate = lib.makeVariantGate(VARIANTS_PER_PATH);
  const templateGate = lib.makeTemplateGate(EXAMPLES_PER_TEMPLATE);
  const queued = new Set();
  const queue = [];
  const referrer = new Map(); // реальний URL → {from, text}
  const byFinal = new Map(); // кінцевий URL → запис сторінки (для дедуплікації редиректів)
  const pages = [];
  const skipped = { external: new Set(), file: 0, unsafe: [], variants: 0, templates: 0 };
  let seq = 0;
  let stopReason = 'done';
  const endpointAgg = new Map(); // заблоковані не-GET ендпоінти: «METHOD /шаблон|причина» → скільки разів
  const allowedAgg = new Map(); // дозволені правилами allowlist POST
  let spaCount = 0;
  let finished = false; // поки обхід іде, файл позначається як неповний (interrupted)
  let fatal = '';

  const snapshot = () => ({
    crawl_id: crawlId, generated: new Date().toISOString(), base_url: lib.redactUrl(BASE),
    authenticated: authState === 'none' ? false : authState === 'ok' ? true : 'expired',
    complete: finished && stopReason === 'done', stop_reason: finished ? stopReason : 'interrupted', error: fatal, max_pages: MAX_PAGES, max_depth: MAX_DEPTH,
    duration_ms: Date.now() - started, pages: pages.map(publicRec), templates: templateGate.summary(),
    skipped: { external: skipped.external.size, file: skipped.file, unsafe: skipped.unsafe.slice(0, 50), limit: queue.length,
      variants: skipped.variants, templates: skipped.templates },
    spa_enabled: SPA_ON,
    blocked_endpoints: [...endpointAgg.entries()].slice(0, 60).map(([k, n]) => { const i = k.lastIndexOf('|'); return { endpoint: k.slice(0, i), reason: k.slice(i + 1), count: n }; }),
    allowed_posts: [...allowedAgg.entries()].slice(0, 30).map(([k, n]) => ({ endpoint: k, count: n })),
  });
  const save = () => writeAtomic(OUT, snapshot());

  const noteSkip = (why, url, from) => {
    if (why === 'external') skipped.external.add(new URL(url).host);
    else if (why === 'file') skipped.file++;
    else if (why === 'unsafe' && skipped.unsafe.length < 100 && !skipped.unsafe.some((x) => x.url === lib.redactUrl(url))) {
      skipped.unsafe.push({ url: lib.redactUrl(url), word: lib.unsafeWord(url), found_on: from ? lib.redactUrl(from) : '' });
    }
  };
  const push = (raw, depth, from, text, zone) => {
    const url = lib.normalizeUrl(raw, BASE);
    if (!url || queued.has(url)) return;
    const why = lib.skipReason(url, BASE);
    if (why) { noteSkip(why, url, from); return; }
    if (!variantGate(url)) { skipped.variants++; return; }
    if (!templateGate.allow(url)) { skipped.templates++; return; }
    queued.add(url);
    const dynamic = lib.templatePath(new URL(url).pathname).dynamic;
    referrer.set(url, { from: from || '', text: clip(text, 40) });
    queue.push({ url, depth, prio: from ? lib.linkPriority(zone, dynamic) : 0, seq: seq++ });
  };
  for (const s of seeds) push(s, 0, '', '', 'content');

  const reachPath = (url) => {
    const chain = [];
    let cur = url;
    for (let i = 0; i < 8 && cur; i++) {
      const r = referrer.get(cur);
      chain.unshift({ path: pathOf(cur), via: r ? r.text : '' });
      cur = r && r.from;
    }
    return chain;
  };
  const pathOf = (u) => { try { const x = new URL(lib.redactUrl(u)); return x.pathname + x.search + x.hash; } catch (e) { return String(u).slice(0, 120); } };
  const publicRec = (r) => { const o = Object.assign({}, r); delete o._req; return o; };

  // Стан SPA як запис карти: ключ virtual_path (маршрут + шлях навігації), тому різні стани одного URL не зливаються.
  const stateRecord = (st, seed) => {
    const r = { url: seed.url, final_url: lib.redactUrl(BASE.replace(/\/$/, '') + st.route), virtual_path: st.virtual_path, route: st.route, depth: st.depth,
      found_on: pathOf(seed._req), status: seed.status, attempts: 1, load_ms: 0, console_errors: [], failed_requests: [], framework: seed.framework,
      title: st.title, link_count: 0, links: [], template: '', template_dynamic: false, login_wall: false };
    for (const k of ['forms', 'loose_fields', 'buttons', 'tables', 'headings', 'pagination', 'search', 'filters', 'empty_state', 'dialogs', 'iframes', 'lang', 'h1']) r[k] = st[k];
    Object.assign(r, { state_id: st.state_id, state_kind: st.state_kind, nav_path: st.nav_path, load_state: st.load_state, tabs: st.tabs, requests: st.requests, api_samples: st.api_samples,
      blocked_requests: st.blocked_requests, allowed_posts: st.allowed_posts, modal: st.modal || null });
    r.reach_path = [{ path: '/', via: '' }].concat(st.nav_path.map((n, i) => ({ path: lib.statePath(st.route, st.nav_path.slice(0, i + 1)), via: n.text })));
    r.kind = lib.classifyPage(r);
    r.risk = lib.riskFlags(r);
    return r;
  };

  let browser = null;
  try {
    browser = await chromium.launch({ headless: true, channel: process.env.QA_BROWSER === 'chromium' ? undefined : 'chrome' });
    const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, storageState: stateFile, serviceWorkers: 'block' });
    const newSink = () => ({ blocked: [], blockedNav: [], blockedEndpoints: [], allowedPosts: [] });
    let cur = newSink();
    await installGuard(ctx, { inScope: (u) => lib.sameScope(u, BASE), navTimeout: NAV_TIMEOUT, sink: () => cur, cap: CAP.errors, postRules: POST_RULES, base: BASE });

    const tryVisit = async (item, attempt) => {
      const page = await ctx.newPage();
      cur = newSink();
      const consoleErrors = [], failed = [];
      page.on('console', (m) => { if (m.type() === 'error' && consoleErrors.length < CAP.errors && !lib.CONSOLE_NOISE.test(m.text())) consoleErrors.push(clip(m.text(), 200)); });
      page.on('pageerror', (e) => { if (consoleErrors.length < CAP.errors) consoleErrors.push('pageerror: ' + clip(e.message, 200)); });
      const samplePromises = [];
      page.on('response', (r) => { samplePromises.push(lib.apiSample(r, BASE).catch(() => null)); });
      page.on('response', (r) => { if (r.status() >= 400 && failed.length < CAP.errors) failed.push(r.request().method() + ' ' + clip(lib.redactUrl(r.url()), 160) + ' -> ' + r.status()); });
      const t0 = Date.now();
      const rec = { _req: item.url, url: lib.redactUrl(item.url), depth: item.depth, found_on: referrer.get(item.url) ? pathOf(referrer.get(item.url).from || '') : '', status: 0,
        attempts: attempt };
      const finish = async () => {
        rec.api_samples = lib.dedupeSamples(await Promise.all(samplePromises));
        rec.load_ms = Date.now() - t0;
        rec.console_errors = consoleErrors;
        rec.failed_requests = failed;
        rec.blocked_requests = cur.blocked.slice();
        for (const e of cur.blockedEndpoints) { const k = e.endpoint + '|' + e.reason; endpointAgg.set(k, (endpointAgg.get(k) || 0) + 1); }
        for (const e of cur.allowedPosts) allowedAgg.set(e, (allowedAgg.get(e) || 0) + 1);
        if (cur.blocked.length) { // наслідки нашого ж блокування не вважаємо помилками сайту
          const re = /ERR_FAILED|Failed to fetch|NetworkError|ERR_BLOCKED/i;
          rec.blocked_effects = consoleErrors.filter((e) => re.test(e));
          rec.console_errors = consoleErrors.filter((e) => !re.test(e));
        }
        return page.close().catch(() => {});
      };
      try {
        const resp = await page.goto(item.url, { waitUntil: 'domcontentloaded', timeout: attempt > 1 ? NAV_TIMEOUT * 1.5 : NAV_TIMEOUT });
        rec.status = resp ? resp.status() : 0;
        const chain = [];
        for (let rq = resp && resp.request(); rq && rq.redirectedFrom() && chain.length < 10;) { rq = rq.redirectedFrom(); chain.unshift(lib.redactUrl(rq.url())); }
        if (chain.length) rec.redirect_chain = chain;
        await page.waitForLoadState('networkidle', { timeout: 5000 }).catch(() => {});
        const final = lib.normalizeUrl(page.url(), BASE) || page.url();
        rec.final_url = lib.redactUrl(final);
        if (!lib.sameScope(final, BASE) || lib.skipReason(final, BASE)) { // страховка: маршрут мав скасувати це раніше
          rec.error_kind = 'redirected_out';
          rec.redirected_to = lib.redactUrl(final);
          rec.final_url = '';
          await finish();
          return { rec };
        }
        if (byFinal.has(final) && byFinal.get(final) !== rec) { // інша адреса привела на вже відому сторінку
          const known = byFinal.get(final);
          (known.requested_urls = known.requested_urls || []).push(rec.url);
          await finish();
          return { alias: true };
        }
        let data;
        for (let i = 0; i < 2; i++) {
          try { data = await page.evaluate(extract, CAP); break; } catch (e) {
            if (i === 0 && /context was destroyed|navigation/i.test(String(e.message))) { await page.waitForLoadState('load', { timeout: 8000 }).catch(() => {}); continue; }
            throw e;
          }
        }
        const links = [];
        const seen = new Set();
        rec.unsafe_links = [];
        for (const l of data.links) {
          const u = lib.normalizeUrl(l.href, BASE);
          if (!u || seen.has(u)) continue;
          seen.add(u);
          const why = lib.skipReason(u, BASE);
          if (why) noteSkip(why, u, item.url);
          if (why === 'unsafe' && rec.unsafe_links.length < 10) rec.unsafe_links.push({ url: lib.redactUrl(u), word: lib.unsafeWord(u) });
          if (why) continue;
          links.push({ href: u, text: clip(l.text, 50), zone: l.zone, visible: l.visible !== false });
        }
        Object.assign(rec, data);
        delete rec.links;
        rec.link_count = links.length;
        rec.links = links.slice(0, 60).map((l) => ({ href: lib.redactUrl(l.href), text: l.text, zone: l.zone, visible: l.visible }));
        const tpl = lib.templatePath(new URL(final).pathname);
        rec.template = tpl.pattern;
        rec.template_dynamic = tpl.dynamic;
        // Екран входу замість сторінки: або редирект на /login, або (SPA на кшталт ExtJS) форма пароля прямо на тій самій адресі, хоча сесію завантажено.
        const asked = lib.isLoginPath(new URL(item.url).pathname);
        rec.login_wall = !!(data.has_password && !asked && (lib.isLoginPath(new URL(final).pathname) || !!stateFile));
        if (rec.status >= 400) rec.error_kind = 'http';
        else if (item.depth < MAX_DEPTH) for (const l of links) push(l.href, item.depth + 1, item.url, l.text, l.zone);
        let extra = [];
        const isSpaCandidate = true; // SPA-режим увімкнено явно (EXPLORE_SPA=1): пробуємо на початковій сторінці незалежно від евристик
        if (SPA_ON && item.depth === 0 && !rec.login_wall && rec.status < 400 && spaCount < 2 && isSpaCandidate) {
          spaCount++;
          const res = await spa.exploreSpa(page, { base: BASE, cfg: SPA_CFG, sink: () => cur, extract, caps: CAP, deadline: Date.now() + SPA_BUDGET_MS, clip });
          const init = res.states[0];
          for (const k of ['forms', 'loose_fields', 'buttons', 'tables', 'headings', 'pagination', 'search', 'filters', 'empty_state', 'dialogs', 'iframes']) rec[k] = init[k];
          Object.assign(rec, { route: init.route, state_id: init.state_id, state_kind: 'initial', nav_path: [], load_state: init.load_state, tabs: init.tabs, requests: init.requests });
          rec.spa = { ready: res.ready, states: res.states.length, hidden_nav: res.hidden_nav, skipped_nav: res.skipped_nav, menus: res.menus, modals_seen: res.modals_seen, notes: res.notes };
          extra = res.states.slice(1).map((st) => stateRecord(st, rec));
        }
        byFinal.set(final, rec);
        await finish();
        return { rec, extra };
      } catch (e) {
        rec.error = clip(e.message, 200);
        rec.error_kind = lib.categorizeError(e.message, cur.blockedNav.length > 0);
        if (cur.blockedNav.length) rec.blocked_navigation = cur.blockedNav.slice(0, 5);
        await finish();
        const retry = attempt === 1 && (rec.error_kind === 'timeout' || rec.error_kind === 'network');
        return { rec, retry };
      }
    };

    while (queue.length) {
      if (pages.filter((p) => !p.state_id || p.state_kind === 'initial').length >= MAX_PAGES) { stopReason = 'page_limit'; break; }
      if (Date.now() - started >= BUDGET_MS) { stopReason = 'budget'; break; }
      const item = queue.splice(lib.pickNext(queue), 1)[0];
      let res = await tryVisit(item, 1);
      if (res.retry) res = await tryVisit(item, 2);
      if (res.alias) continue;
      const rec = res.rec;
      rec.kind = lib.classifyPage(rec);
      rec.risk = lib.riskFlags(rec);
      rec.reach_path = reachPath(item.url);
      pages.push(rec);
      for (const e of res.extra || []) pages.push(e); // стани SPA одного обходу: окремі записи, не лічаться в ліміт сторінок
      if (rec.login_wall && authState === 'ok') authState = 'expired'; // сесія зі storageState застаріла
      if (authState === 'expired' && pages.filter((p) => p.login_wall).length >= 3) { stopReason = 'auth_expired'; break; }
      save(); // часткове збереження: якщо процес вб'ють за таймаутом, дані не пропадуть
    }
  } catch (e) {
    stopReason = 'error';
    fatal = clip(e && e.message || e, 300);
    console.error(e && e.stack || e);
  } finally {
    if (browser) await browser.close().catch(() => {});
    finished = true;
    save();
  }
  if (fatal) process.exit(1);
}

main().catch((e) => { console.error(e && e.stack || e); process.exit(1); });
