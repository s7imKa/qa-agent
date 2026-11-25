// Спільний охоронець запитів для Site Explorer і Assertion Engine.
//  - не-GET запити (POST, PUT, PATCH, DELETE...) завжди скасовуються;
//  - навігація за межі дозволеного домену чи на «небезпечну» адресу (logout, delete, ...) скасовується, і не лише перший запит,
//    а й кожен редирект: Location перевіряється до того, як браузер піде за ним, тож сервер кінцевий запит не отримує.
// Модуль нічого не імпортує з Playwright: приймає готовий context.
'use strict';
const lib = require('./explorer_lib.js');

/**
 * @param ctx   Playwright BrowserContext
 * @param opts  { inScope(url) -> bool, navTimeout, sink() -> {blocked:[], blockedNav:[], aborted?:Set, allowedPosts?:[], blockedEndpoints?:[]}, cap,
 *                postRules?: правила allowlist для POST, base?: базова адреса, maxAllowedPosts? }
 */
function installGuard(ctx, opts) {
  const cap = opts.cap || 10;
  const why = (url) => (!opts.inScope(url) ? 'out_of_scope' : lib.unsafeWord(url) ? 'unsafe:' + lib.unsafeWord(url) : '');
  return ctx.route('**/*', async (route) => {
    const r = route.request();
    const url = r.url();
    const sink = opts.sink();
    const abort = () => { if (sink.aborted) sink.aborted.add(url); return route.abort(); };
    if (!['GET', 'HEAD', 'OPTIONS'].includes(r.method())) {
      const tpl = r.method() + ' ' + lib.endpointTemplate(url);
      // POST дозволяється лише за явним правилом allowlist проєкту (за замовчуванням порожній); PUT, PATCH, DELETE не дозволяються ніколи
      const d = lib.postDecision(r.method(), url, r.postData(), r.headers()['content-type'], opts.postRules, opts.base);
      if (d.allow && (sink.allowedPosts || []).length < (opts.maxAllowedPosts || 200)) {
        if (sink.allowedPosts) sink.allowedPosts.push(tpl);
        return route.continue();
      }
      if (sink.blocked.length < cap) sink.blocked.push(r.method() + ' ' + lib.sanitizeText(lib.redactUrl(url), 160));
      if (sink.blockedEndpoints) sink.blockedEndpoints.push({ endpoint: tpl, reason: d.reason });
      return abort();
    }
    if (!r.isNavigationRequest()) return route.continue();
    let reason = why(url);
    let blockedUrl = url;
    if (!reason) {
      // Браузер сам іде за редиректами, і route їх не бачить. Тому отримуємо відповідь без редиректів, перевіряємо Location
      // і лише потім віддаємо її браузеру (наступний крок знову пройде через route).
      try {
        const resp = await route.fetch({ maxRedirects: 0, timeout: (opts.navTimeout || 20000) * 1.5 });
        const loc = resp.status() >= 300 && resp.status() < 400 ? resp.headers()['location'] : '';
        if (loc) { const target = new URL(loc, url).toString(); reason = why(target); if (reason) blockedUrl = target; }
        if (!reason) return route.fulfill({ response: resp });
      } catch (e) { return abort(); }
    }
    sink.blockedNav.push({ url: lib.redactUrl(blockedUrl), why: reason });
    return abort();
  });
}

module.exports = { installGuard };
