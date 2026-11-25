// SPA-режим Site Explorer: безпечне дослідження застосунків, де розділи відкриваються кліками (React/Vue із history чи hash-роутингом,
// Ext JS-адмінки), а не посиланнями. Модуль нічого не імпортує з Playwright: отримує готову сторінку.
//
// Принципи безпеки:
//  - клікаються лише ВИДИМІ елементи навігації (меню, вкладки, пункти nav/aside/header та селектори проєкту) з текстом без дій
//    створення, редагування, збереження, видалення, оплати, публікації, підтвердження, виходу (lib.spaMutatingText);
//  - allow_texts проєкту може дозволити точну назву розділу (наприклад «Система Оплат»), deny_texts забороняє;
//  - не-GET запити блокує guard.js (за замовчуванням усі; POST лише за явним allowlist);
//  - модальні вікна закриваються Escape чи кнопкою закриття, а якщо не вийшло, сторінка перезавантажується;
//  - ніщо не заповнюється й не відправляється.
// Одиниця карти це СТАН: маршрут + шлях навігації. Різні стани одного URL не зливаються.
'use strict';
const lib = require('./explorer_lib.js');

const DEFAULT_NAV = ['nav a[href]', 'nav button', 'nav [role=button]', '[role=navigation] a[href]', '[role=navigation] button', '[role=navigation] [role=button]',
  '[role=menubar] [role=menuitem]', 'aside a[href]', 'aside button', 'header a[href]', 'header button'];
const TAB_SELECTORS = ['[role=tab]', '.x-tab'];
const CLOSE_TEXTS = ['закрити', 'close', '×', 'x'];

// ---------------------------------------------------------------- код, що виконується в сторінці
const IN_PAGE = {
  install: () => {
    if (window.__qaObs) return;
    window.__qaLast = Date.now();
    new MutationObserver(() => { window.__qaLast = Date.now(); }).observe(document.documentElement, { childList: true, subtree: true, characterData: true });
    window.__qaObs = 1;
  },
  busy: () => {
    const vis = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).display !== 'none';
    const extBusy = !!(window.Ext && window.Ext.Ajax && typeof window.Ext.Ajax.isLoading === 'function' && window.Ext.Ajax.isLoading());
    const masks = [...document.querySelectorAll('.x-mask,[class*="loading" i],[class*="spinner" i],[aria-busy=true]')].some(vis);
    return { busy: extBusy || masks, last: window.__qaLast || 0, now: Date.now() };
  },
  discover: (entries) => {
    const vis = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).display !== 'none';
    const txt = (el) => String(el.innerText || el.getAttribute('aria-label') || el.title || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    const out = [], seen = new Set(), counter = {};
    for (const e of entries) {
      let list = [];
      try { list = [...document.querySelectorAll(e.css)]; } catch (err) { continue; }
      for (const el of list) {
        if (seen.has(el)) continue;
        seen.add(el);
        const text = txt(el);
        const key = e.css + '|' + text;
        const n = counter[key] || 0;
        counter[key] = n + 1;
        const cls = String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className || '');
        out.push({ css: e.css, zone: e.zone, text, n, tag: el.tagName.toLowerCase(), role: el.getAttribute('role') || '', href: el.href || '', visible: vis(el),
          disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true' || /x-item-disabled|x-btn-disabled|disabled/.test(cls),
          active: el.getAttribute('aria-selected') === 'true' || !!el.getAttribute('aria-current') || /x-tab-active|x-btn-pressed|custom-button-maintab-active|(^|\s)active(\s|$)/.test(cls),
          popup: el.getAttribute('aria-haspopup') || '', target: el.target || '' });
      }
    }
    return out;
  },
  locate: (a) => {
    const txt = (el) => String(el.innerText || el.getAttribute('aria-label') || el.title || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    let list = [];
    try { list = [...document.querySelectorAll(a.css)]; } catch (err) { return -1; }
    const hits = list.map((el, i) => [el, i]).filter(([el]) => txt(el) === a.text);
    return hits[a.n] ? hits[a.n][1] : -1;
  },
  signature: () => {
    const vis = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).display !== 'none';
    const t = (el) => String(el.innerText || el.getAttribute('aria-label') || el.title || el.value || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    const q = (css) => [...document.querySelectorAll(css)].filter(vis);
    const tabs = q('[role=tab],.x-tab').map((e) => t(e) + (e.getAttribute('aria-selected') === 'true' || /x-tab-active/.test(e.className) ? '*' : ''));
    return {
      route: location.pathname + location.search + location.hash, title: document.title,
      heads: q('h1,h2,h3,.x-panel-header-title,.x-window-header-title').map(t).slice(0, 10), tabs: tabs.slice(0, 20),
      tables: q('table,[role=grid],[role=table]').slice(0, 6).map((tb) => [...tb.querySelectorAll('th,[role=columnheader]')].filter(vis).map(t).join(',')),
      fields: q('input,select,textarea').map((e) => e.getAttribute('name') || e.id || e.getAttribute('aria-label') || e.type).slice(0, 40),
      buttons: q('button,[role=button],input[type=button]').map(t).slice(0, 60),
      active: q('[aria-selected=true],[aria-current],.x-tab-active,.x-btn-pressed,.custom-button-maintab-active').map(t).slice(0, 10),
    };
  },
  modals: () => {
    const vis = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).display !== 'none';
    const t = (el) => String(el.innerText || el.getAttribute('aria-label') || el.title || el.value || '').replace(/\s+/g, ' ').trim().slice(0, 60);
    return [...document.querySelectorAll('.x-window,[role=dialog],dialog[open],[aria-modal=true]')].filter(vis).slice(0, 3).map((m) => ({
      title: t(m.querySelector('.x-window-header-title,h1,h2,h3,[role=heading]') || m).slice(0, 80),
      buttons: [...m.querySelectorAll('button,[role=button],.x-btn')].filter(vis).map(t).filter(Boolean).slice(0, 8),
      fields: [...m.querySelectorAll('input,select,textarea')].filter(vis).map((e) => ({ type: e.getAttribute('type') || e.tagName.toLowerCase(), name: e.getAttribute('name') || e.id || e.getAttribute('aria-label') || '' })).slice(0, 12),
    }));
  },
  menus: () => {
    const vis = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden' && getComputedStyle(el).display !== 'none';
    return [...document.querySelectorAll('[role=menu],.x-menu')].filter(vis).slice(0, 2).map((m) => [...m.querySelectorAll('[role=menuitem],.x-menu-item')].filter(vis).map((i) => String(i.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 50)).filter(Boolean).slice(0, 20));
  },
};

// ---------------------------------------------------------------- допоміжне
function trackRequests(page, o_base) {
  const st = { inflight: new Set(), log: [], samples: [], docLoads: 0 };
  page.on('request', (r) => { if (['xhr', 'fetch'].includes(r.resourceType())) st.inflight.add(r); });
  const done = (r) => st.inflight.delete(r);
  page.on('requestfinished', done);
  page.on('requestfailed', done);
  page.on('response', (r) => {
    if (!['xhr', 'fetch'].includes(r.request().resourceType())) return;
    st.log.push(r.request().method() + ' ' + lib.endpointTemplate(r.url()) + ' ' + r.status());
    st.samples.push(lib.apiSample(r, o_base).catch(() => null)); // паралельно до log: однакові індекси
  });
  page.on('load', () => { st.docLoads++; });
  return st;
}

async function waitStable(page, st, timeout, quiet = 500) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeout) {
    await page.evaluate(IN_PAGE.install).catch(() => {});
    const m = await page.evaluate(IN_PAGE.busy).catch(() => null);
    if (m && st.inflight.size === 0 && !m.busy && m.now - m.last >= quiet) return 'ready';
    await page.waitForTimeout(120);
  }
  return 'timeout';
}

const keyOf = (c) => c.css + '|' + c.text + '|' + c.n;

async function locateNav(page, step) {
  const idx = await page.evaluate(IN_PAGE.locate, step).catch(() => -1);
  return idx >= 0 ? page.locator(step.css).nth(idx) : null;
}

function summarizeRequests(log) {
  const m = new Map();
  for (const l of log) { const e = m.get(l) || 0; m.set(l, e + 1); }
  return [...m.entries()].slice(0, 20).map(([k, v]) => { const i = k.lastIndexOf(' '); return { endpoint: k.slice(0, i), status: Number(k.slice(i + 1)), count: v }; });
}

// ---------------------------------------------------------------- основний обхід
/**
 * @param page  Playwright Page із завантаженим SPA
 * @param o     { base, inScope, cfg:{navSelectors,allowTexts,denyTexts,maxStates,maxInner,readyTimeoutMs}, sink(), extract, caps, deadline, clip }
 */
async function exploreSpa(page, o) {
  const cfg = o.cfg || {};
  const maxStates = Number(cfg.maxStates || 30), maxInner = Number(cfg.maxInner || 8);
  const lower = (a) => (a || []).map((x) => String(x).toLowerCase());
  const allowT = lower(cfg.allowTexts), denyT = lower(cfg.denyTexts);
  const entries = [...(cfg.navSelectors || []).map((css) => ({ css, zone: 'nav' })), ...DEFAULT_NAV.map((css) => ({ css, zone: 'nav' })), ...TAB_SELECTORS.map((css) => ({ css, zone: 'tab' }))];
  const st = trackRequests(page, o.base);
  const out = { states: [], skipped_nav: [], hidden_nav: [], menus: [], modals_seen: 0, notes: [], ready: '' };
  const seenSkip = new Set(), seenSig = new Map();
  const sink = () => o.sink();

  const decide = (c) => {
    const lt = c.text.toLowerCase();
    if (!c.text) return 'no_text';
    if (!c.visible) return 'hidden';
    if (c.disabled) return 'disabled';
    if (denyT.includes(lt)) return 'deny_list';
    if (lib.spaMutatingText(c.text) && !allowT.includes(lt)) return 'mutating_text';
    if (c.target === '_blank') return 'new_window';
    if (c.href) {
      const u = lib.normalizeUrl(c.href, o.base);
      if (!u) return 'bad_href';
      const why = lib.skipReason(u, o.base);
      if (why) return 'href_' + why;
    }
    return null;
  };
  const note = (c, reason) => {
    const k = keyOf(c) + '|' + reason;
    if (seenSkip.has(k)) return;
    seenSkip.add(k);
    const row = { text: o.clip(c.text, 40), zone: c.zone, reason };
    if (reason === 'hidden') { if (out.hidden_nav.length < 40) out.hidden_nav.push(row); } else if (out.skipped_nav.length < 60) out.skipped_nav.push(row);
  };

  const snapshot = async () => {
    const s = await page.evaluate(IN_PAGE.signature);
    return Object.assign(s, { hash: require('crypto').createHash('sha1').update(JSON.stringify([s.route, s.title, s.heads, s.tabs, s.tables, s.fields, s.buttons, s.active])).digest('hex').slice(0, 10) });
  };

  const capture = async (navPath, kind, loadState, sinceReq, sinceBlocked, sinceEndpoints, sinceAllowed) => {
    const sig = await snapshot();
    const data = await page.evaluate(o.extract, o.caps);
    data.buttons = (data.buttons || []).filter((b) => b.visible !== false);
    data.forms = (data.forms || []).filter((f) => f.visible !== false).map((f) => Object.assign({}, f, { fields: (f.fields || []).filter((x) => x.visible !== false) }));
    data.loose_fields = (data.loose_fields || []).filter((x) => x.visible !== false);
    delete data.links;
    const route = sig.route;
    return Object.assign(data, {
      state_id: lib.stateId(route, navPath), route, virtual_path: lib.statePath(route, navPath), nav_path: navPath, state_kind: kind, title: o.clip(sig.title, 120),
      signature: sig.hash, tabs: sig.tabs, active: sig.active, load_state: loadState, depth: navPath.length,
      api_samples: lib.dedupeSamples(await Promise.all(st.samples.slice(sinceReq))), requests: summarizeRequests(st.log.slice(sinceReq)), blocked_requests: sink().blocked.slice(sinceBlocked), blocked_endpoints: (sink().blockedEndpoints || []).slice(sinceEndpoints),
      allowed_posts: (sink().allowedPosts || []).slice(sinceAllowed),
    });
  };

  const waitReady = async () => {
    let state = 'timeout';
    for (let i = 0; i < 4; i++) {
      state = await waitStable(page, st, Number(cfg.readyTimeoutMs || 12000));
      const cands = await page.evaluate(IN_PAGE.discover, entries);
      if (cands.some((c) => c.visible && c.text)) return state; // SPA показала навігацію: готова
      await page.waitForTimeout(1500);
    }
    return state === 'ready' ? 'ready_no_nav' : state;
  };

  const closeModal = async () => {
    for (let i = 0; i < 3; i++) {
      const m = await page.evaluate(IN_PAGE.modals).catch(() => []);
      if (!m.length) return true;
      if (i === 0) await page.keyboard.press('Escape');
      else {
        const tool = page.locator('.x-tool-close,[aria-label="Close" i],[aria-label="Закрити" i]').first();
        const rx = new RegExp('^(' + CLOSE_TEXTS.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|') + ')$', 'i');
        const txt = page.locator('.x-window button,.x-window [role=button],[role=dialog] button,dialog button').filter({ hasText: rx }).first();
        if (await tool.count()) await tool.click({ timeout: 2000 }).catch(() => {});
        else if (await txt.count()) await txt.click({ timeout: 2000 }).catch(() => {});
        else break;
      }
      await page.waitForTimeout(400);
    }
    return !(await page.evaluate(IN_PAGE.modals).catch(() => [])).length;
  };

  const reset = async () => {
    await page.goto(o.base, { waitUntil: 'domcontentloaded', timeout: Number(cfg.navTimeoutMs || 20000) }).catch(() => {});
    st.inflight.clear();
    return waitReady();
  };

  out.ready = await waitReady();
  const initialSig = await snapshot();
  const initial = await capture([], 'initial', out.ready, 0, 0, 0, 0);
  out.states.push(initial);
  seenSig.set(initialSig.hash, initial.state_id);
  let current = initialSig;
  const mainKeys = new Set();

  async function visit(parentPath, depth) {
    const cands = await page.evaluate(IN_PAGE.discover, entries);
    const level = depth === 1 ? cands : cands.filter((c) => !mainKeys.has(keyOf(c)));
    if (depth === 1) cands.forEach((c) => mainKeys.add(keyOf(c)));
    let inner = 0;
    for (const c of level) {
      const reason = decide(c);
      if (reason) { note(c, reason); continue; }
      if (out.states.length >= maxStates) { out.notes.push('Досягнуто ліміт станів (' + maxStates + ')'); return; }
      if (Date.now() > o.deadline) { out.notes.push('Вичерпано час SPA-обходу'); return; }
      if (depth > 1 && ++inner > maxInner) return;
      const step = { text: c.text, css: c.css, n: c.n, role: c.role, zone: c.zone };
      const loc = await locateNav(page, step);
      if (!loc) { note(c, 'not_locatable'); continue; }
      const marks = [st.log.length, sink().blocked.length, (sink().blockedEndpoints || []).length, (sink().allowedPosts || []).length];
      const loads = st.docLoads;
      try { await loc.click({ timeout: 3000 }); } catch (e) { note(c, /intercepts pointer events/.test(String(e.message)) ? 'overlay' : 'click_failed'); await closeModal(); continue; }
      const loadState = await waitStable(page, st, Number(cfg.stepTimeoutMs || 10000));
      if (st.docLoads > loads) { // клік призвів до повного завантаження: це не перехід усередині SPA
        note(c, 'full_navigation');
        await reset();
        current = await snapshot();
        continue;
      }
      const navPath = parentPath.concat([step]);
      const modals = await page.evaluate(IN_PAGE.modals).catch(() => []);
      const menus = await page.evaluate(IN_PAGE.menus).catch(() => []);
      if (menus.length) { out.menus.push({ opener: o.clip(c.text, 40), items: menus[0] }); await page.keyboard.press('Escape'); await page.waitForTimeout(300); }
      const after = await snapshot();
      if (modals.length) {
        out.modals_seen++;
        const rec = await capture(navPath, 'modal', loadState, marks[0], marks[1], marks[2], marks[3]);
        rec.modal = modals[0];
        if (!out.states.some((s) => s.state_id === rec.state_id)) out.states.push(rec);
        if (!(await closeModal())) { out.notes.push('Модальне вікно не закрилось: перезавантажено сторінку'); await reset(); }
        current = await snapshot();
        continue;
      }
      if (after.hash === current.hash) { note(c, 'no_change'); continue; }
      const dup = seenSig.get(after.hash);
      if (dup) { note(c, 'same_content_as:' + dup); current = after; continue; }
      const rec = await capture(navPath, depth === 1 ? 'module' : 'tab', loadState, marks[0], marks[1], marks[2], marks[3]);
      out.states.push(rec);
      seenSig.set(after.hash, rec.state_id);
      current = after;
      if (depth === 1 && cfg.maxDepth !== 1) await visit(navPath, 2);
    }
  }

  try { await visit([], 1); } catch (e) { out.notes.push('Обхід перервано: ' + o.clip(e.message, 120)); }
  return out;
}

module.exports = { exploreSpa, locateNav, waitStable, trackRequests, IN_PAGE, DEFAULT_NAV };
