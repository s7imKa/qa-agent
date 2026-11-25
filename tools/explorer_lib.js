// Чиста логіка Site Explorer без браузера: нормалізація URL, межі обходу, небезпечні посилання, шаблони шляхів,
// очищення тексту, класифікація сторінок і ознаки ризику. Тестується окремо (tests/test_explorer.py через node).
'use strict';

const TRACKING = /^(utm_|fbclid$|gclid$|yclid$|_ga$|mc_)/i;
const SENSITIVE_PARAM = /^(token|access_token|id_token|refresh_token|key|api_key|apikey|sig|signature|session|sessionid|sid|auth|password|pass|pwd|secret|code|jwt|csrf|xsrf|otp)$|token|secret|signature/i;
const FILE_EXT = /\.(pdf|zip|rar|7z|gz|tar|exe|dmg|pkg|apk|doc|docx|xls|xlsx|ppt|pptx|csv|jpg|jpeg|png|gif|webp|svg|ico|mp3|mp4|avi|mov|woff2?|ttf|eot|xml|json|txt)$/i;

// Слова в шляху чи query, що вказують на дію, а не на сторінку. GET на такі адреси може змінити стан сайту.
// HARD: небезпечно завжди. SOFT: небезпечно лише з параметрами запиту або поруч зі «станом» (кошик, обране).
const HARD = new Set(['logout', 'logoff', 'signout', 'signoff', 'exit', 'quit', 'delete', 'remove', 'destroy', 'drop', 'erase', 'wipe',
  'purge', 'clear', 'flush', 'reset', 'unsubscribe', 'deactivate', 'cancel', 'approve', 'reject', 'decline', 'confirm', 'activate',
  'publish', 'unpublish', 'pay', 'buy', 'purchase', 'refund', 'charge', 'send', 'revoke', 'restart', 'reboot', 'shutdown',
  'вихід', 'вийти', 'видалити', 'видалення', 'скасувати', 'скасування', 'очистити', 'підтвердити', 'оплатити']);
const SOFT = new Set(['add', 'create', 'new', 'set', 'update', 'toggle', 'like', 'follow', 'vote', 'subscribe', 'enable', 'disable',
  'lock', 'unlock', 'grant', 'invite', 'import', 'sync', 'run', 'execute', 'trigger', 'start', 'stop', 'apply', 'submit', 'save']);
const STATE_NOUNS = new Set(['cart', 'basket', 'wishlist', 'favorites', 'favourites', 'bookmark', 'compare']);

function decode(s) {
  try { return decodeURIComponent(String(s)); } catch (e) { return String(s); }
}

// «deleteUser?x=1» → [delete, user, x, 1]; «log_out», «sign-out», «logOut» → [log, out] ...
function tokens(str) {
  return decode(str).replace(/([a-z0-9])([A-Z])/g, '$1 $2').replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2').toLowerCase()
    .split(/[^a-z0-9а-яіїєґ]+/).filter(Boolean);
}

// Повертає слово, через яке адреса вважається небезпечною, або null.
function unsafeWord(url) {
  let u;
  try { u = new URL(url); } catch (e) { return null; }
  const toks = tokens(u.pathname + ' ' + u.search);
  const cands = toks.slice();
  for (let i = 0; i + 1 < toks.length; i++) cands.push(toks[i] + toks[i + 1]); // log+out → logout
  for (const w of cands) if (HARD.has(w)) return w;
  const hasQuery = u.search.length > 1;
  const stateful = toks.some((t) => STATE_NOUNS.has(t));
  for (const w of cands) if (SOFT.has(w) && (hasQuery || stateful)) return w;
  return null;
}

function normalizeUrl(raw, base) {
  let u;
  try { u = new URL(raw, base); } catch (e) { return null; }
  if (u.protocol !== 'http:' && u.protocol !== 'https:') return null;
  if (!/^#!?\//.test(u.hash)) u.hash = ''; // hash-маршрути SPA (#/orders) зберігаємо, решту (#top) відкидаємо
  const keep = [];
  for (const [k, v] of u.searchParams) if (!TRACKING.test(k)) keep.push([k, v]);
  keep.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  u.search = '';
  for (const [k, v] of keep) u.searchParams.append(k, v);
  if (u.pathname.length > 1 && u.pathname.endsWith('/')) u.pathname = u.pathname.slice(0, -1);
  return u.toString();
}

// Те, що зберігаємо у файлі й показуємо моделі: без логіна/пароля в URL і без значень токенів.
function redactUrl(raw) {
  let u;
  try { u = new URL(raw); } catch (e) { return String(raw).slice(0, 200); }
  u.username = '';
  u.password = '';
  for (const k of [...u.searchParams.keys()]) if (SENSITIVE_PARAM.test(k)) u.searchParams.set(k, 'REDACTED');
  return u.toString();
}

function sameScope(url, baseUrl) {
  try {
    const a = new URL(url), b = new URL(baseUrl);
    return a.hostname === b.hostname || a.hostname.endsWith('.' + b.hostname);
  } catch (e) { return false; }
}

function skipReason(url, baseUrl) {
  if (!sameScope(url, baseUrl)) return 'external';
  const u = new URL(url);
  if (FILE_EXT.test(u.pathname)) return 'file';
  if (unsafeWord(url)) return 'unsafe';
  return null;
}

// Не даємо календарям і фільтрам породити тисячі сторінок: максимум `limit` варіантів query на один шлях.
function makeVariantGate(limit) {
  const seen = new Map();
  return function allow(url) {
    const u = new URL(url);
    const set = seen.get(u.pathname) || new Set();
    if (set.has(u.search)) return true;
    if (set.size >= limit) return false;
    set.add(u.search);
    seen.set(u.pathname, set);
    return true;
  };
}

function segTemplate(s) {
  if (/^\d+$/.test(s)) return ':id';
  if (/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(s)) return ':uuid';
  if (/^[0-9a-f]{12,}$/i.test(s)) return ':hash';
  if (/^\d{4}-\d{2}-\d{2}$/.test(s)) return ':date';
  if (/\d/.test(s) && /[-_]/.test(s) && s.length >= 6) return ':slug';
  return s;
}

// /product/123 → /product/:id
function templatePath(pathname) {
  const t = pathname.split('/').map((s) => (s ? segTemplate(decode(s)) : s)).join('/') || '/';
  return { pattern: t, dynamic: t.includes(':') };
}

// Динамічні сторінки одного шаблону (/p/1, /p/2, ...) мають однакову будову: беремо `limit` прикладів, решту лише рахуємо.
function makeTemplateGate(limit) {
  const map = new Map();
  return {
    allow(url) {
      const u = new URL(url);
      const t = templatePath(u.pathname);
      if (!t.dynamic) return true;
      const keys = [...new Set([...u.searchParams.keys()])].sort().join(',');
      const key = t.pattern + '?' + keys;
      const e = map.get(key) || { pattern: t.pattern, count: 0, examples: [], skipped: 0 };
      map.set(key, e);
      if (e.examples.includes(url)) return true;
      e.count++;
      if (e.examples.length < limit) { e.examples.push(url); return true; }
      e.skipped++;
      return false;
    },
    summary() { return [...map.values()].sort((a, b) => b.count - a.count).slice(0, 30); },
  };
}

// Черга за пріоритетом: менше значення — раніше; за рівних умов — менша глибина, потім порядок додавання.
function pickNext(queue) {
  let best = 0;
  for (let i = 1; i < queue.length; i++) {
    const a = queue[i], b = queue[best];
    if (a.prio < b.prio || (a.prio === b.prio && (a.depth < b.depth || (a.depth === b.depth && a.seq < b.seq)))) best = i;
  }
  return best;
}

function linkPriority(zone, dynamic) {
  if (dynamic) return 4;
  return { nav: 1, footer: 2 }[zone] || 3;
}

// Усе, що йде з сайту, вважаємо недовіреним: прибираємо керівні й невидимі символи, переноси, обрізаємо.
function sanitizeText(s, n = 80) {
  return String(s == null ? '' : s)
    .replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff]/g, ' ')
    .replace(/\s+/g, ' ').trim().slice(0, n);
}

// Окремі види помилок. blocked — чи була навігація скасована самим Explorer.
function categorizeError(message, blocked) {
  const m = String(message || '');
  if (blocked) return 'blocked_by_explorer';
  if (/Download is starting/i.test(m)) return 'download';
  if (/Timeout/i.test(m)) return 'timeout';
  if (/net::ERR_|NS_ERROR|ECONNREFUSED|ENOTFOUND|ECONNRESET|Navigation failed/i.test(m)) return 'network';
  return 'script';
}

const LOGIN_PATH = /(^|[\/_-])(login|signin|sign-in|log-in|auth|sso|account\/login)([\/_.-]|$)/i;
const DESTRUCTIVE = /(видал|delete|remove|скасув|cancel|очист|clear|знищ|destroy|деактив|deactivate|заблок|block|вийти|logout|вихід|sign out)/i;
const PAYMENT = /(оплат|сплат|\bpay\b|payment|checkout|buy|купит|\bcard\b|картк|cvv|cvc|iban)/i;
const AUTHWORD = /(logout|log out|sign out|sign in|login|вихід|вийти|увійти|вхід)/i;

function isLoginPath(p) { return LOGIN_PATH.test(p || ''); }

function allFields(rec) {
  return [].concat(...(rec.forms || []).map((f) => f.fields || []), rec.loose_fields || []);
}

function riskFlags(rec) {
  const fields = allFields(rec);
  const labels = fields.map((f) => [f.type, f.name, f.label, f.autocomplete].join(' '));
  const texts = (rec.buttons || []).map((b) => b.text).concat((rec.links || []).map((l) => l.text));
  const destructive = [...new Set(texts.filter((t) => DESTRUCTIVE.test(t)))].slice(0, 8);
  return {
    destructive,
    auth: !!rec.has_password || fields.some((f) => f.type === 'password') || texts.some((t) => AUTHWORD.test(t)),
    payment: !!rec.has_card_field || fields.some((f) => /^cc-/.test(f.autocomplete || '')) || labels.some((l) => PAYMENT.test(l)) ||
      (rec.buttons || []).some((b) => PAYMENT.test(b.text)),
    upload: !!rec.has_file_input || fields.some((f) => f.type === 'file'),
    state_changing_links: (rec.unsafe_links || []).length,
  };
}

// Тип сторінки для Test Planner. Порядок перевірок важливий: від найсильнішої ознаки до найслабшої.
function classifyPage(rec) {
  if ((rec.status || 0) >= 400 || rec.error_kind) return 'error';
  const fields = allFields(rec);
  if (rec.has_password || fields.some((f) => f.type === 'password')) return 'login';
  const rows = (rec.tables || []).reduce((n, t) => n + (t.rows || 0), 0);
  if ((rec.tables || []).length && (rows >= 2 || rec.pagination)) return 'list';
  const meaningful = (rec.forms || []).filter((f) => (f.fields || []).length >= 2 && !/search|filter/i.test(f.id || ''));
  if (meaningful.length && !(rec.tables || []).length) return 'form';
  if (rec.framework && (rec.link_count || 0) <= 3 && ((rec.buttons || []).length || (rec.dialogs || 0))) return 'spa-shell';
  if ((rec.link_count || 0) <= 2 && (rec.buttons || []).length >= 3 && !(rec.forms || []).length) return 'spa-shell';
  if (rec.template_dynamic) return 'detail';
  if ((rec.tables || []).length) return 'list';
  return 'static';
}


// Повідомлення консолі, які не є помилками сайту (політика браузера щодо unload тощо). Спільне для Explorer і Assertion Engine.
const CONSOLE_NOISE = /Permissions policy violation|Third-party cookie|Download the React DevTools/i;

// Секрети в довільному тексті (повідомлення консолі, помилки): токени, JWT, Bearer, значення password=... → REDACTED.
function redactText(s, n = 300) {
  return sanitizeText(String(s == null ? '' : s)
    .replace(/Bearer\s+[A-Za-z0-9._~+\/-]+=*/gi, 'Bearer REDACTED')
    .replace(/eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{4,}/g, 'JWT_REDACTED')
    .replace(/((?:token|password|passwd|pwd|secret|api[_-]?key|apikey|authorization|session(?:id)?|sid|signature|sig)["']?\s*[:=]\s*["']?)[^\s"'&,;]+/gi, '$1REDACTED'), n);
}

// Текст кнопки чи посилання, яке рушій ніколи не натискає: видалення, оплата, публікація, відправка, вихід.
const DANGEROUS_TEXT = /(видал|delete|remove|знищ|destroy|скасув|cancel|оплат|сплат|\bpay\b|payment|buy|купит|замовит|order now|опублік|publish|надісл|\bsend\b|submit|підтверд|confirm|approve|затверд|вийти|вихід|log ?out|sign ?out|деактив|deactivate|заблок|block|очист|clear|reset|скинути акаунт)/i;
function dangerousText(t) { return DANGEROUS_TEXT.test(String(t || '')); }


// ---------------------------------------------------------------- SPA-режим
// Текст елемента, який у SPA-режимі НІКОЛИ не натискається: створення, редагування, збереження, видалення, оплата, публікація,
// відправка, підтвердження, вихід. Суворіший за dangerousText, бо в SPA кнопки не посилання й дію не видно з href.
const SPA_MUTATING = /(створ|додат|\badd\b|create|\bnew\b|(?<![а-яіїєґ])нов(ий|а|е)(?![а-яіїєґ])|зберег|\bsave\b|редаг|\bedit\b|змін|update|видал|delete|remove|оплат|\bpay\b|payment|опублік|publish|надісл|\bsend\b|submit|підтверд|confirm|approve|затверд|(?<![а-яіїєґ])так(?![а-яіїєґ])|\byes\b|\bok\b|вийти|вихід|log ?out|sign ?out|призупин|suspend|активув|activate|деактив|deactivate|блок|block|import|імпорт|експорт|export|завант|upload|download|застос|apply|очист|clear|reset|скас|cancel|перенест|move|reboot|restart|перезав)/i;
function spaMutatingText(t) { return SPA_MUTATING.test(String(t || '')); }

function slugify(t) {
  return String(t || '').toLowerCase().replace(/[^a-z0-9а-яіїєґ]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 40) || 'x';
}

// Стабільний ідентифікатор стану SPA: маршрут + шлях навігації (не залежить від порядку обходу).
function stateId(route, navPath) {
  return require('crypto').createHash('sha1').update(route + '|' + navPath.map((n) => n.text + '#' + (n.n || 0)).join('>')).digest('hex').slice(0, 8);
}
// Видимий унікальний шлях стану в карті: маршрут + @ + сегменти навігації. Це ключ, а не справжня адреса.
function statePath(route, navPath) {
  return navPath.length ? route.replace(/\/$/, '') + '/@' + navPath.map((n) => slugify(n.text)).join('/') : route;
}

// Шаблон ендпоінта без ідентифікаторів: /ej/tbls/payments/123 → /ej/tbls/payments/:id
function endpointTemplate(url) {
  try { return templatePath(new URL(url).pathname).pattern; } catch (e) { return String(url).slice(0, 80); }
}

// Додаткові слова, що забороняють саме POST-ендпоінт (для навігації GET вони не застосовуються: /payment це звичайна сторінка).
const POST_UNSAFE = new Set(['del', 'payment', 'payments', 'billing', 'auth', 'login', 'token', 'refresh', 'password', 'passwd', 'upload', 'import', 'sync', 'run', 'execute', 'start', 'stop']);
const BODY_ACTION_KEYS = /^(action|op|operation|method|cmd|command|mode)$/i;
/**
 * Рішення щодо не-GET запиту. За замовчуванням (allowlist порожній) УСІ блокуються. Дозволяється лише POST, який збігається
 * з явним правилом проєкту: {path: '/api/search' | '^/api/q/', body_keys: ['q','limit'], max_body: 4096}.
 * Назва ендпоінта з небезпечним словом (delete, pay, logout...) не дозволяється навіть за правилом.
 * «Повертає дані» не означає «безпечний»: безпечним POST робить лише рішення людини, записане в allowlist.
 */
function postDecision(method, url, body, contentType, rules, base) {
  if (String(method).toUpperCase() !== 'POST') return { allow: false, reason: 'method_not_allowed' };
  if (!Array.isArray(rules) || !rules.length) return { allow: false, reason: 'no_allowlist' };
  let u;
  try { u = new URL(url); } catch (e) { return { allow: false, reason: 'bad_url' }; }
  if (!sameScope(url, base)) return { allow: false, reason: 'out_of_scope' };
  if (unsafeWord(url)) return { allow: false, reason: 'unsafe_word:' + unsafeWord(url) };
  const bad = tokens(u.pathname).find((t) => POST_UNSAFE.has(t));
  if (bad) return { allow: false, reason: 'unsafe_word:' + bad };
  for (let i = 0; i < rules.length; i++) {
    const r = rules[i] || {};
    if (String(r.method || 'POST').toUpperCase() !== 'POST' || !r.path) continue;
    const pathOk = String(r.path).startsWith('^') ? new RegExp(r.path).test(u.pathname) : u.pathname === r.path;
    if (!pathOk) continue;
    if (!Array.isArray(r.body_keys) || !r.body_keys.length) return { allow: false, reason: 'rule_without_body_keys' };
    const text = body == null ? '' : String(body);
    if (text.length > (Number(r.max_body) || 4096)) return { allow: false, reason: 'body_too_large' };
    if (!/json/i.test(String(contentType || ''))) return { allow: false, reason: 'not_json' };
    let obj;
    try { obj = JSON.parse(text || '{}'); } catch (e) { return { allow: false, reason: 'bad_json' }; }
    if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return { allow: false, reason: 'body_not_object' };
    const extra = Object.keys(obj).filter((k) => !r.body_keys.includes(k));
    if (extra.length) return { allow: false, reason: 'unexpected_keys:' + extra.slice(0, 3).join(',') };
    for (const k of Object.keys(obj)) {
      if (BODY_ACTION_KEYS.test(k) && typeof obj[k] === 'string' && unsafeWord('http://x/' + obj[k])) return { allow: false, reason: 'unsafe_value:' + k };
    }
    return { allow: true, rule: i, note: r.note || '' };
  }
  return { allow: false, reason: 'not_in_allowlist' };
}


// ---------------------------------------------------------------- адаптивність, API, сценарії стану
const VIEWPORTS = { desktop: { width: 1440, height: 900 }, tablet: { width: 768, height: 1024 }, mobile: { width: 390, height: 844 } };

// Імена полів JSON-відповіді (без значень): так не зберігаємо персональних даних, але бачимо контракт.
function jsonKeys(v) {
  if (Array.isArray(v)) {
    const first = v.find((x) => x && typeof x === 'object' && !Array.isArray(x));
    return first ? Object.keys(first).slice(0, 30).map((k) => '[].' + k) : ['[]'];
  }
  return v && typeof v === 'object' ? Object.keys(v).slice(0, 30) : [];
}

// Зразок XHR/fetch-відповіді для API-перевірок: метод, шаблон ендпоінта, статус, тип, час, поля JSON (лише для GET власного домену).
async function apiSample(resp, base) {
  const req = resp.request();
  if (!['xhr', 'fetch'].includes(req.resourceType())) return null;
  const url = resp.url();
  const s = { method: req.method(), endpoint: endpointTemplate(url), status: resp.status(), own: sameScope(url, base),
    content_type: String(resp.headers()['content-type'] || '').split(';')[0].trim().slice(0, 40) };
  try { const t = req.timing(); if (t && t.responseEnd >= 0) s.ms = Math.round(t.responseEnd); } catch (e) { /* час недоступний */ }
  if (s.own && s.method === 'GET' && resp.status() < 400 && /json/i.test(s.content_type)) {
    try {
      const body = await resp.body();
      s.bytes = body.length;
      if (body.length <= 200000) s.json_keys = jsonKeys(JSON.parse(body.toString('utf8')));
    } catch (e) { /* не JSON або велике тіло */ }
  }
  return s;
}

function dedupeSamples(list, cap = 15) {
  const seen = new Set(), out = [];
  for (const s of list) {
    if (!s) continue;
    const k = s.method + ' ' + s.endpoint + ' ' + s.status;
    if (seen.has(k)) continue;
    seen.add(k);
    out.push(s);
    if (out.length >= cap) break;
  }
  return out;
}

// Дозволені дії декларативного сценарію стану (кошик, авторизація, збереження після перезавантаження). Усе інше відхиляється.
const SCENARIO_ACTIONS = ['goto', 'click', 'reload', 'expect_visible', 'expect_hidden', 'expect_storage', 'expect_url'];
function scenarioProblems(sc) {
  const bad = [];
  if (!sc || typeof sc !== 'object' || !sc.name || !Array.isArray(sc.steps) || !sc.steps.length) return ['потрібні name і steps'];
  sc.steps.forEach((st, i) => {
    if (!st || !SCENARIO_ACTIONS.includes(st.action)) bad.push('крок ' + (i + 1) + ': дія «' + (st && st.action) + '» не підтримується');
    else if (['click', 'expect_visible', 'expect_hidden'].includes(st.action) && !st.text) bad.push('крок ' + (i + 1) + ': потрібен text');
    else if (st.action === 'goto' && !(typeof st.path === 'string' && st.path.startsWith('/'))) bad.push('крок ' + (i + 1) + ': path має починатися з /');
    else if (st.action === 'expect_storage' && !(st.local || st.cookie)) bad.push('крок ' + (i + 1) + ': потрібен local або cookie');
  });
  return bad;
}

module.exports = {
  tokens, unsafeWord, normalizeUrl, redactUrl, sameScope, skipReason, makeVariantGate, templatePath, makeTemplateGate,
  pickNext, linkPriority, sanitizeText, categorizeError, redactText, dangerousText, CONSOLE_NOISE, VIEWPORTS, jsonKeys, apiSample, dedupeSamples, SCENARIO_ACTIONS, scenarioProblems, spaMutatingText, slugify, stateId, statePath, endpointTemplate, postDecision, isLoginPath, riskFlags, classifyPage,
};
