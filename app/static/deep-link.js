/* pagetide:// links (ADR 0049). A link can come from any web page or document, so following one only moves around the app:
   no feedback, no model call, no download, nothing written to the library. This file is the one place a link is parsed.
   UMD: parse / normalize / findMatch / open are Node-testable; boot() and ready() are the page wiring. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else { root.PTDeepLink = api; api.boot(root); }
})(typeof window !== 'undefined' ? window : this, function () {
  'use strict';

  const SCHEMES = ['pagetide', 'pagetide-dev'];   // the shell has already refused the other build's scheme
  const LIMITS = { url: 4096, key: 1000, project: 100, quote: 300, page: 10000 };
  const VIEWS = ['today', 'library', 'profile', 'page'];
  const STORE = 'pt-deeplink', STORE_TTL = 60000;   // a handed-over link is followed at once or not at all
  const TEXT = {
    bad: '没找到这个链接指向的内容', project: '没找到这个项目', paper: '没找到这篇论文', page: '没找到这一页',
    quote: '原文没找到这句', noPdf: '这篇还没有本地 PDF，先打开了论文详情', tour: '指引进行中，链接没有打开；结束后再点一次',
    busy: '先关掉当前的对话框，再点一次链接', draft: '正在创建或导入项目，链接没有打开；完成后再点一次',
    failed: '链接没能打开', unshown: 'PDF 没能显示',
  };

  const has = (object, name) => Object.prototype.hasOwnProperty.call(object, name);
  function decode(value, max) {
    let text;
    try { text = decodeURIComponent(value); } catch (e) { return null; }
    if (!text || [...text].length > max || /[\u0000-\u001f\u007f-\u009f]/.test(text)) return null;
    return text;
  }

  /* The whole grammar; anything outside it is null. */
  function parse(url) {
    if (typeof url !== 'string' || url.length > LIMITS.url) return null;
    const found = /^([a-z-]+):\/\/(paper|project|settings)(?:\/([^/?#]*))?(?:\?([^#]*))?$/.exec(url);
    if (!found || !SCHEMES.includes(found[1])) return null;
    const [, , target, segment, query] = found;
    const allowed = target === 'paper' ? ['project', 'page', 'quote'] : target === 'project' ? ['view'] : [];
    const params = {};
    for (const part of query ? query.split('&') : []) {
      const at = part.indexOf('=');
      const name = part.slice(0, at);
      if (at < 1 || !allowed.includes(name) || has(params, name)) return null;
      params[name] = part.slice(at + 1);
    }
    if (target === 'settings') return segment || query !== undefined ? null : { target };
    const id = decode(segment || '', target === 'paper' ? LIMITS.key : LIMITS.project);
    // "." and "..": URL parsers collapse them, percent-encoded or not, so no link can carry them.
    if (id === null || id === '.' || id === '..') return null;
    if (target === 'project') {
      const view = has(params, 'view') ? params.view : 'today';
      return VIEWS.includes(view) ? { target, project: id, view } : null;
    }
    const link = { target, key: id };
    if (has(params, 'project')) { link.project = decode(params.project, LIMITS.project); if (link.project === null) return null; }
    if (has(params, 'page')) {
      if (!/^[1-9]\d{0,4}$/.test(params.page) || Number(params.page) > LIMITS.page) return null;
      link.page = Number(params.page);
    }
    if (has(params, 'quote')) {
      link.quote = decode(params.quote, LIMITS.quote);
      if (link.quote === null || !link.page || !normalize(link.quote)) return null;
    }
    return link;
  }

  /* Matching ignores case, spacing, hyphenation, accents and the shape of quotation marks (same rule as app/mcp_tools.py). */
  function normalizeChar(ch) {
    let out = '';
    // One code point at a time, so lowercasing never depends on the neighbours (Greek final sigma).
    for (const part of ch.normalize('NFKD')) out += part.toLowerCase();
    return out.replace(/[\s\x1c-\x1f\x85\p{M}\p{Pd}\u00ad\u200b-\u200f\u2060\ufeff\u2212]/gu, '')
      .replace(/[‘’‚‛′]/g, "'").replace(/[“”„‟″]/g, '"');
  }
  function normalize(text) {
    let out = '';
    for (const ch of String(text)) out += normalizeChar(ch);
    return out;
  }
  /* pieces: the page's text in order. The first occurrence as {from:{piece,offset}, to:{piece,offset}} (to is exclusive). */
  function findMatch(pieces, quote) {
    const wanted = normalize(quote);
    if (!wanted) return null;
    let joined = '';
    const where = [];
    pieces.forEach((text, piece) => {
      let offset = 0;
      for (const ch of String(text)) {
        const out = normalizeChar(ch);
        for (let i = 0; i < out.length; i++) where.push([piece, offset, offset + ch.length]);
        joined += out;
        offset += ch.length;
      }
    });
    const at = joined.indexOf(wanted);
    if (at < 0) return null;
    const first = where[at], last = where[at + wanted.length - 1];
    return { from: { piece: first[0], offset: first[1] }, to: { piece: last[0], offset: last[2] } };
  }

  /* Follow a parsed link on the main page. Everything the page can do is in `hooks`. */
  async function open(link, hooks) {
    if (hooks.tourActive()) return hooks.toast(TEXT.tour);
    if (hooks.dialogOpen()) return hooks.toast(TEXT.busy);
    if (!link) return hooks.toast(TEXT.bad);
    const close = async () => (await hooks.closeOverlays()) !== false;   // false: something could not be saved
    const leave = async (url) => { if (await close()) hooks.go(url); };
    if (link.target === 'settings') return leave('/settings.html');
    const known = (id) => hooks.projects().some((p) => p.id === id);
    if (link.project && !known(link.project)) return hooks.toast(TEXT.project);
    const moveTo = async (id) => { if (id && id !== hooks.currentProject()) await hooks.switchProject(id); };
    if (link.target === 'project') {
      if (link.view === 'page') return leave('/project.html?project_id=' + encodeURIComponent(link.project));
      if (!await close()) return;
      await moveTo(link.project);
      return hooks.selectView(link.view);
    }
    // Asks only what is already here; /api/pdf/prepare would download a missing PDF.
    const info = await hooks.api('/api/pdf/local', { key: link.key });
    if (!info.found) return hooks.toast(TEXT.paper);
    if (!await close()) return;
    await moveTo(link.project);
    if (link.page && info.pdf) {
      await hooks.openReader(link.key, info.title);
      const shown = await hooks.showPlace(link.page, link.quote || null);
      if (!shown) return;                              // the reader was closed or moved on meanwhile
      if (shown.unshown) return hooks.toast(TEXT.unshown);
      if (!shown.page) return hooks.toast(TEXT.page);
      if (link.quote && !shown.quote) hooks.toast(TEXT.quote);
      return;
    }
    await hooks.openDetail(link.key);
    if (link.page) hooks.toast(TEXT.noPdf);
  }

  // ---------------------------------------------------------------- page wiring
  let win = null, indexHooks = null, held = null, chain = Promise.resolve();

  function notice(message) {
    if (win.PT?.toast) return win.PT.toast(message, 'warn');
    const el = win.document.createElement('div');
    el.textContent = message;
    el.setAttribute('role', 'status');
    el.style.cssText = 'position:fixed;right:16px;bottom:16px;z-index:9999;max-width:360px;padding:10px 14px;border-radius:var(--r-md,8px);'
      + 'background:var(--surface-2,#eee);color:var(--text,#111);border:1px solid var(--line-strong,#999)';
    win.document.body.appendChild(el);
    setTimeout(() => el.remove(), 4000);
  }

  async function take() {
    const invoke = win.__TAURI_INTERNALS__?.invoke;
    return invoke ? await invoke('take_deep_link') : null;
  }

  function stored() {
    const raw = win.sessionStorage.getItem(STORE);
    if (!raw) return null;
    win.sessionStorage.removeItem(STORE);
    try {
      const { url, at } = JSON.parse(raw);
      return Date.now() - at <= STORE_TTL ? url : null;
    } catch (e) { return null; }
  }

  const page = () => win.location.pathname.replace(/^\//, '').replace(/\.html$/, '') || 'index';

  /* Any page but the main one: hand the link to the main page, unless leaving would cost the person their work. */
  async function forward() {
    const url = await take();
    if (!url) return;
    if (win.PTTour?.current()) return notice(TEXT.tour);
    const link = parse(url);
    if (!link) return notice(TEXT.bad);
    if (page() === 'project_creation' || page() === 'import') return notice(TEXT.draft);
    if (link.target === 'settings' && page() === 'settings') return;
    if (win.document?.querySelector('dialog[open]')) return notice(TEXT.busy);
    // The page's own question about unsaved work (settings, project, map). Staying drops the link.
    if (win.PTLeave && !(await win.PTLeave())) return;
    win.sessionStorage.setItem(STORE, JSON.stringify({ url, at: Date.now() }));
    win.location.href = '/';
  }

  function arrived() {
    chain = chain.then(async () => {
      if (page() !== 'index') return forward();
      if (!indexHooks) return;                         // still loading: ready() takes it
      const url = stored() || await take() || held;   // the newest wins
      held = null;
      if (url) await open(parse(url), indexHooks);
    }).catch(() => notice(TEXT.failed));
    return chain;
  }

  function boot(root) {
    win = root;
    win.PTDeepLinkArrived = arrived;
    if (page() !== 'index') arrived();
  }

  /* Asked by the main page while it starts: is it here to follow a link? The link is kept for ready(). */
  async function waiting() {
    try { held = stored() || await take() || held; } catch (e) { /* no link */ }
    return held !== null;
  }

  /* The main page calls this once its projects are loaded and it has decided about the tour. */
  function ready(hooks) { indexHooks = hooks; return arrived(); }

  return { parse, normalize, findMatch, open, boot, waiting, ready, TEXT, LIMITS };
});
