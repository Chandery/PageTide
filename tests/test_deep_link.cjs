// pagetide:// links (ADR 0049): the grammar, the quote match, and what following a link is allowed to do.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('node:fs');
const path = require('node:path');
const L = require('../app/static/deep-link.js');

const q = encodeURIComponent;

test('the link forms parse', () => {
  assert.deepStrictEqual(L.parse('pagetide://settings'), { target: 'settings' });
  assert.deepStrictEqual(L.parse('pagetide-dev://settings/'), { target: 'settings' });
  assert.deepStrictEqual(L.parse('pagetide://project/p1'), { target: 'project', project: 'p1', view: 'today' });
  assert.deepStrictEqual(L.parse('pagetide://project/p1?view=profile'), { target: 'project', project: 'p1', view: 'profile' });
  const key = 'https://doi.org/10.48550/arxiv.1706.03762';
  assert.deepStrictEqual(L.parse(`pagetide://paper/${q(key)}`), { target: 'paper', key });
  assert.deepStrictEqual(L.parse(`pagetide://paper/${q(key)}?project=p1&page=4&quote=${q('注意力 & 机制?')}`),
    { target: 'paper', key, project: 'p1', page: 4, quote: '注意力 & 机制?' });
});

test('anything else is refused', () => {
  for (const url of [
    null, '', 'https://settings', 'pagetide:settings', 'pagetide://other', 'pagetide://settings?x=1', 'pagetide://settings/x',
    'pagetide://settings#a', 'pagetide://paper', 'pagetide://paper/', 'pagetide://paper/a/b', 'pagetide://paper/%',
    'pagetide://paper/a?page=0', 'pagetide://paper/a?page=10001', 'pagetide://paper/a?page=1.5', 'pagetide://paper/a?page=-1',
    'pagetide://paper/a?quote=hi', 'pagetide://paper/a?page=1&quote=', 'pagetide://paper/a?page=1&page=2',
    'pagetide://paper/a?page=1&run=1', 'pagetide://paper/a?__proto__=1', 'pagetide://paper/a?view=today',
    'pagetide://paper/a%00', 'pagetide://project/p1?view=settings', 'pagetide://project/p1?page=1',
    `pagetide://paper/a?page=1&quote=${'x'.repeat(301)}`, `pagetide://paper/${'k'.repeat(1001)}`,
    `pagetide://paper/a?page=1&quote=${'x'.repeat(5000)}`,
  ]) assert.strictEqual(L.parse(url), null, String(url));
});

test('the grammar vectors shared with app/link_opener.py', () => {
  for (const [url, expected] of JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/link_grammar_vectors.json'), 'utf8'))) {
    assert.deepStrictEqual(L.parse(url), expected, JSON.stringify(url));
  }
});

test('quote matching ignores case, spacing, hyphenation, accents and quote marks', () => {
  assert.strictEqual(L.normalize('The “Trans-\nformer” ﬁxes Café'), 'the"transformer"fixescafe');
  const pieces = ['We propose a new net', 'work architecture, the Trans-', 'former, based solely on attention.'];
  const found = L.findMatch(pieces, 'network  architecture, the Transformer');
  assert.deepStrictEqual(found, { from: { piece: 0, offset: 17 }, to: { piece: 2, offset: 6 } });
  assert.strictEqual(pieces[0].slice(17) + pieces[2].slice(0, 6), 'netformer');
  assert.strictEqual(L.findMatch(pieces, 'recurrent networks'), null);
  assert.strictEqual(L.findMatch(pieces, '  '), null);
  const ligature = L.findMatch(['an efﬁcient one'], 'efficient');
  assert.deepStrictEqual(ligature, { from: { piece: 0, offset: 3 }, to: { piece: 0, offset: 11 } });
});

function page(overrides = {}) {
  const calls = [];
  const record = (name, value) => (...args) => { calls.push([name, ...args]); return value; };
  const hooks = {
    calls,
    toast: record('toast'), tourActive: () => false, dialogOpen: () => false,
    projects: () => [{ id: 'p1' }, { id: 'p2' }], currentProject: () => 'p1',
    switchProject: record('switchProject'), selectView: record('selectView'), go: record('go'),
    closeOverlays: record('closeOverlays'), openReader: record('openReader'), openDetail: record('openDetail'),
    showPlace: record('showPlace', { page: true, quote: true }),
    api: record('api', { found: true, pdf: true, title: 'T' }),
    ...overrides,
  };
  return hooks;
}
const names = (hooks) => hooks.calls.map((c) => c[0]);
const follow = async (url, hooks) => { await L.open(L.parse(url), hooks); return hooks.calls; };

test('a passage link asks only for the local file and opens the reader there', async () => {
  const hooks = page();
  await follow('pagetide://paper/k1?page=3&quote=hello', hooks);
  assert.deepStrictEqual(hooks.calls, [['api', '/api/pdf/local', { key: 'k1' }], ['closeOverlays'], ['openReader', 'k1', 'T'], ['showPlace', 3, 'hello']]);
});

test('without a local PDF only the detail card opens; nothing is downloaded', async () => {
  const hooks = page({ api: async () => ({ found: true, pdf: false, title: 'T' }) });
  await follow('pagetide://paper/k1?page=3', hooks);
  assert.deepStrictEqual(names(hooks), ['closeOverlays', 'openDetail', 'toast']);
});

test('a missing quote or page says so', async () => {
  let hooks = page({ showPlace: async () => ({ page: true, quote: false }) });
  await follow('pagetide://paper/k1?page=3&quote=nothere', hooks);
  assert.deepStrictEqual(hooks.calls.at(-1), ['toast', L.TEXT.quote]);
  hooks = page({ showPlace: async () => ({ page: false, quote: false }) });
  await follow('pagetide://paper/k1?page=99', hooks);
  assert.deepStrictEqual(hooks.calls.at(-1), ['toast', L.TEXT.page]);
});

test('unknown paper, project or link: a toast and nothing else', async () => {
  let hooks = page({ api: async () => ({ found: false }) });
  await follow('pagetide://paper/nope?page=1', hooks);
  assert.deepStrictEqual(hooks.calls, [['toast', L.TEXT.paper]]);
  for (const url of ['pagetide://paper/k1?project=zz', 'pagetide://project/zz']) {
    hooks = page();
    await follow(url, hooks);
    assert.deepStrictEqual(hooks.calls, [['toast', L.TEXT.project]]);
  }
  hooks = page();
  await follow('pagetide://nonsense', hooks);
  assert.deepStrictEqual(hooks.calls, [['toast', L.TEXT.bad]]);
});

test('project tabs, the project page and settings', async () => {
  let hooks = page();
  await follow('pagetide://project/p2?view=profile', hooks);
  assert.deepStrictEqual(hooks.calls, [['closeOverlays'], ['switchProject', 'p2'], ['selectView', 'profile']]);
  hooks = page();
  await follow('pagetide://project/p1?view=library', hooks);
  assert.deepStrictEqual(hooks.calls, [['closeOverlays'], ['selectView', 'library']]);
  hooks = page();
  await follow('pagetide://project/p2?view=page', hooks);
  assert.deepStrictEqual(hooks.calls, [['closeOverlays'], ['go', '/project.html?project_id=p2']]);
  hooks = page();
  await follow('pagetide://settings', hooks);
  assert.deepStrictEqual(hooks.calls, [['closeOverlays'], ['go', '/settings.html']]);
});

test('no navigation during the tour or behind a dialog', async () => {
  for (const [override, text] of [[{ tourActive: () => true }, L.TEXT.tour], [{ dialogOpen: () => true }, L.TEXT.busy]]) {
    const hooks = page(override);
    await follow('pagetide://paper/k1?page=1', hooks);
    assert.deepStrictEqual(hooks.calls, [['toast', text]]);
  }
});

test('the page does not download, create a session or store text on a link’s account', () => {
  const html = fs.readFileSync(path.join(__dirname, '../app/static/index.html'), 'utf8');
  assert.match(html, /quiet \? await api\('\/api\/pdf\/local'[\s\S]{0,200}: await api\('\/api\/pdf\/prepare'/);
  assert.match(html, /if \(!quiet\) \{ held = null; pet\.sessionPromise = loadReadingSession\(\)/);
  assert.match(html, /if \(quiet\) \{ const hold = holdFor\(key, project\); hold\.saved = extractFulltext\(key, doc, pages\.slice\(\), hold\.gate\); \}/);
  assert.match(html, /if \(!\(await PTDeepLink\.waiting\(\)\)\) \{\s*cnkiResume\(\);\s*autoMaintain\(\);\s*\}/);
  assert.match(html, /if \(!quiet\) autoMaintain\(\);/);
  assert.match(html, /d\.cnki\?\.abstract_partial && !quiet\) cnkiFullAbstract/);
  assert.match(html, /switchProject\(id, \{ quiet: true \}\)/);
});

test('every page takes a waiting link', () => {
  for (const name of ['index', 'settings', 'project', 'route', 'weekly_report', 'guide', 'import', 'project_creation']) {
    const html = fs.readFileSync(path.join(__dirname, `../app/static/${name}.html`), 'utf8');
    assert.ok(html.includes('<script src="/deep-link.js"></script>'), name);
  }
});

function host(pathname, url, extra = {}) {
  const store = new Map(), invoked = [];
  const win = {
    location: { pathname, href: pathname }, sessionStorage: {
      getItem: (k) => store.get(k) ?? null, setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) },
    __TAURI_INTERNALS__: { invoke: async (command) => { invoked.push(command); const out = url; url = null; return out; } },
    PT: { toast: (m) => invoked.push(m) }, ...extra,
  };
  return { win, store, invoked };
}

test('another page hands the link to the main page, but never leaves unfinished work or the tour', async () => {
  let h = host('/settings.html', 'pagetide://project/p1');
  L.boot(h.win); await h.win.PTDeepLinkArrived();
  assert.strictEqual(h.win.location.href, '/');
  assert.strictEqual(JSON.parse(h.store.get('pt-deeplink')).url, 'pagetide://project/p1');
  for (const [at, extra] of [['/import.html', {}], ['/project_creation.html', {}], ['/settings.html', { PTTour: { current: () => ({}) } }]]) {
    h = host(at, 'pagetide://project/p1', extra);
    L.boot(h.win); await h.win.PTDeepLinkArrived();
    assert.strictEqual(h.win.location.href, at);
    assert.strictEqual(h.store.size, 0);
  }
});

const read = (name) => fs.readFileSync(path.join(__dirname, '../app/static', name), 'utf8');
const between = (text, from, to) => {
  const start = text.indexOf(from), end = text.indexOf(to, start + from.length);
  assert.ok(start >= 0 && end > start, from);
  return text.slice(start, end);
};
const vm = require('node:vm');
const tick = () => new Promise((resolve) => setImmediate(resolve));

test('quote normalisation: the vectors shared with app/mcp_tools.py', () => {
  for (const [text, expected] of JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/quote_match_vectors.json'), 'utf8'))) {
    assert.strictEqual(L.normalize(text), expected, JSON.stringify(text));
  }
});

test('automatic maintenance finishes for the project it started for', async () => {
  const calls = [], state = { currentProject: 'p1', maintained: new Set(), maintenance: null };
  const context = vm.createContext({ state, inDemo: () => false, $: () => ({}), toast() {}, renderMaintenance() {}, setTimeout,
    load: async () => {}, cnkiRefresh: (id) => calls.push(['cnki', id]),
    api: async (url, body) => {
      calls.push([url, body?.project_id]);
      if (url === '/api/maintain') return { due: true, job: { id: 'j' } };
      state.currentProject = 'p2';   // a link moved on while the job ran
      return { state: 'done' };
    } });
  vm.runInContext(between(read('index.html'), 'async function autoMaintain()', '// ------------------------------------------------------------- 知网'), context);
  await context.autoMaintain();
  assert.deepStrictEqual(calls, [['/api/maintain', 'p1'], ['/api/jobs/j', undefined], ['cnki', 'p1']]);
});

test('a link pending at start is noticed before maintenance and still opened', async () => {
  const fresh = () => { delete require.cache[require.resolve('../app/static/deep-link.js')]; return require('../app/static/deep-link.js'); };
  let api = fresh();
  let h = host('/', 'pagetide://project/p2?view=profile');
  api.boot(h.win);
  assert.strictEqual(await api.waiting(), true);
  let hooks = page();
  await api.ready(hooks);
  assert.deepStrictEqual(names(hooks), ['closeOverlays', 'switchProject', 'selectView']);
  api = fresh();
  h = host('/', null);
  api.boot(h.win);
  assert.strictEqual(await api.waiting(), false);
});

test('a refused or failed leave drops the link; a stored link expires', async () => {
  let asked = 0;
  let h = host('/settings.html', 'pagetide://project/p1', { PTLeave: async () => { asked++; return false; } });
  L.boot(h.win); await h.win.PTDeepLinkArrived();
  assert.deepStrictEqual([asked, h.win.location.href, h.store.size], [1, '/settings.html', 0]);
  h = host('/project.html', 'pagetide://project/p1', { PTLeave: async () => true });
  L.boot(h.win); await h.win.PTDeepLinkArrived();
  assert.strictEqual(h.win.location.href, '/');

  delete require.cache[require.resolve('../app/static/deep-link.js')];
  const api = require('../app/static/deep-link.js');
  h = host('/', null);
  h.store.set('pt-deeplink', JSON.stringify({ url: 'pagetide://settings', at: Date.now() - 61000 }));
  api.boot(h.win);
  const hooks = page();
  await api.ready(hooks);
  assert.deepStrictEqual(hooks.calls, []);
  assert.strictEqual(h.store.size, 0);
});

test('settings, project and map pages ask before a link takes their unsaved work', async () => {
  let answer = false, state = 'a';
  const win = { PTDialogs: { confirm: async () => answer }, location: {} };
  const context = vm.createContext({ window: win, document: { querySelectorAll: () => [{ id: 'x', type: 'text', value: state, dataset: {} }] } });
  vm.runInContext(between(read('settings.html'), 'let savedState = null;', 'window.onbeforeunload'), context);
  assert.strictEqual(await win.PTLeave(), true);
  vm.runInContext('savedState = formState()', context);
  state = 'b';
  context.document.querySelectorAll = () => [{ id: 'x', type: 'text', value: state, dataset: {} }];
  assert.strictEqual(await win.PTLeave(), false);
  answer = true;
  assert.strictEqual(await win.PTLeave(), true);

  const elements = new Map();
  const element = (s) => elements.get(s) || elements.set(s, { value: '', textContent: '', classList: { toggle() {} },
    replaceChildren() {}, append() {}, setAttribute() {} }).get(s);
  let languages = ['en'], asked = 0;
  const project = vm.createContext({ window: { PTDialogs: { confirm: async () => { asked++; return false; } } }, URLSearchParams,
    location: { search: '?project_id=p1' }, localStorage: { getItem: () => null },
    document: { querySelector: element, createElement: () => element('new') },
    PaperPolicy: { mount: () => ({ set() {}, selected: () => languages, disabled() {}, error() {} }) },
    fetch: async () => ({ ok: true, json: async () => ({ projects: [{ id: 'p1', name: 'N', keywords: [] }] }) }) });
  vm.runInContext(read('project-page.js'), project);
  await tick(); await tick(); await tick();
  assert.strictEqual(await project.window.PTLeave(), true);
  element('[data-role="name"]').value = 'New name';
  assert.strictEqual(await project.window.PTLeave(), false);
  element('[data-role="name"]').value = 'N';
  languages = ['en', 'zh'];
  assert.strictEqual(await project.window.PTLeave(), false);
  assert.strictEqual(asked, 2);
  assert.ok(read('project.html').includes('<script src="/dialogs.js"></script>'));

  const route = { window: {}, dirty: false, notices: [] };
  const map = vm.createContext({ window: route.window, quitOperationPending: () => false, quitNeedsReview: () => route.dirty,
    notice: (m) => route.notices.push(m) });
  vm.runInContext(between(read('route-page.js'), '// A pagetide:// link', 'let quitting = false;'), map);
  assert.strictEqual(await route.window.PTLeave(), true);
  route.dirty = true;
  assert.strictEqual(await route.window.PTLeave(), false);
  assert.strictEqual(route.notices.length, 1);
});

test('leaving for another page waits for the overlays to save, and stays if they cannot', async () => {
  for (const url of ['pagetide://settings', 'pagetide://project/p2?view=page']) {
    let hooks = page({ closeOverlays: async () => false });
    await follow(url, hooks);
    assert.deepStrictEqual(hooks.calls, []);
    let release, done = false;
    hooks = page({ closeOverlays: () => new Promise((resolve) => { release = resolve; }) });
    const following = follow(url, hooks).then(() => { done = true; });
    await tick();
    assert.deepStrictEqual([hooks.calls, done], [[], false]);
    release(true); await following;
    assert.deepStrictEqual(names(hooks), ['go']);
  }
});

test('a note being typed is saved before the reader is left', async () => {
  const html = read('index.html');
  const saved = [], nodes = new Map();
  const node = (s) => nodes.get(s) || nodes.set(s, { value: 'typed', classList: { contains: () => false, add() {}, remove() {} } }).get(s);
  let finish, ok = true;
  const context = vm.createContext({ $: node, window: {}, toast() {}, demoBody: () => ({}), redrawNotes() {}, noteById: () => null,
    noteNumbers: () => ({ idOf: new Map() }), closePicker() {}, closeDetail() {}, hidePreview() {}, clearTimeout,
    PTReaderMentions: { ids: () => [], fromEditable: (t) => t },
    api: (url, body) => new Promise((resolve, reject) => { finish = () => ok ? (saved.push(body.comment), resolve({})) : reject(new Error('no')); }) });
  context.closeReader = () => context.closeNote();
  vm.runInContext(between(html, 'const noteSaves', 'function openNote(') + between(html, 'function closeNote()', '/* @ other notes')
    + between(html, 'async function closeForLink()', 'window.PT.booted') + ';let noteTimer = null, noteOpen = null; globalThis.type = () => { noteOpen = {id: 1, comment: ""}; };', context);
  for (const good of [true, false]) {
    ok = good; context.type();
    let result = null;
    const closing = context.closeForLink().then((r) => { result = r; });
    await tick();
    assert.strictEqual(result, null);
    finish(); await closing;
    assert.strictEqual(result, good);
  }
  assert.deepStrictEqual(saved, ['typed']);
});

test('a linked paper stores nothing until it is used, but loads what it reads at once', async () => {
  const html = read('index.html');
  const calls = [], log = [];
  const node = () => ({ value: "", textContent: "", innerHTML: "", toggleAttribute() {}, classList: { contains: () => true, add() {}, remove() {} } });
  const doc = {}, R = { key: 'k', doc, pageTexts: null };
  const context = vm.createContext({ R, state: { currentProject: 'p', projects: [] }, window: {},
    $: node, setTimeout: (f) => setImmediate(f), lastFol: null, document: { querySelector: () => ({ addEventListener() {} }) }, addIntro() {}, addMsg() {}, growInput() {}, questionDrafts: new Map(), closeReader() {}, setReference() {},
    setAttachPage() {}, hideSel() {}, toast() {}, setFulltextBadge() {}, PTReaderSource: { hash: async () => 'h' },
    api: async (url, body) => {
      if (url.startsWith('/api/qa/session')) { calls.push('session'); return { session: { id: 's' }, history: [] }; }
      calls.push(body ? 'POST text' : 'GET status'); return body ? { pages: 1, chars: 1 } : { pages: 0 };
    } });
  vm.runInContext(between(html, 'const pet = {', '/* A quote shows two lines')
    + between(html, 'async function extractFulltext(', 'function setFulltextBadge('), context);
  const pages = [{ getTextContent: async () => ({ items: [{ str: 'text' }] }) }];
  const run = (code) => vm.runInContext(code, context);
  const settle = async () => { for (let i = 0; i < 6; i++) await tick(); };
  const open = () => {
    calls.length = 0;
    context.window.PTSetContext('k', 'T', 'p', { quiet: true });
    const hold = run("holdFor('k', 'p')");
    hold.saved = context.extractFulltext('k', doc, pages, hold.gate);
  };
  open(); await settle();
  assert.deepStrictEqual(calls, ['GET status']);
  assert.strictEqual(R.pageTexts.join(), 'text');       // the page texts are there for a question at once
  await run('useHeldPaper()'); await settle();
  assert.deepStrictEqual(calls, ['GET status', 'session', 'POST text']);
  // Another card, or closing the reader, before touching the linked paper: nothing is ever stored for it.
  context.window.PTSetContext('other', 'O', 'p');
  open(); await settle();
  context.window.PTSetContext('other', 'O', 'p', {});
  await settle();
  assert.strictEqual(run('useHeldPaper()'), null);
  assert.deepStrictEqual(calls.filter((c) => c === 'POST text'), []);
  assert.match(between(html, 'function closeReader() {', 'function readerControls()'), /held = null;/);
  assert.match(html, /for \(const type of \['pointerdown', 'wheel', 'touchmove', 'keydown'\]\) \{\s*for \(const id of \['#readerPages', '#readerThumbs'\]\)/);
  assert.doesNotMatch(html, /document\.addEventListener\(type, \(event\) => \{ if \(event\.isTrusted\)/);
  assert.match(between(html, 'async function ask(question)', 'openPet(); pet.busy = true;'), /useHeldPaper\(\)/);
});

test('a PDF that only the built-in preview can show is not called a missing page', async () => {
  const hooks = page({ showPlace: async () => ({ unshown: true }) });
  await follow('pagetide://paper/k1?page=3&quote=x', hooks);
  assert.deepStrictEqual(hooks.calls.at(-1), ['toast', L.TEXT.unshown]);
  let hidden = false;
  const context = vm.createContext({ R: { epoch: 1, doc: null }, $: () => ({ classList: { contains: () => hidden } }) });
  vm.runInContext(between(read('index.html'), 'async function showLinkedPlace(', '/* The PDF\'s links'), context);
  assert.strictEqual((await context.showLinkedPlace(3, null)).unshown, true);
  hidden = true;
  assert.strictEqual(await context.showLinkedPlace(3, null), null);
});

test('the linked place is scrolled to after a pending layout restore, so the mark ends up on screen', async () => {
  const frames = [];
  const box = { clientHeight: 600, scrollTop: 0, scrollTo({ top }) { this.scrollTop = top; } };
  const pageDiv = { querySelector: () => ({}) };
  const wrap = { isConnected: true, querySelector: () => pageDiv };
  box.querySelector = () => wrap;
  const context = vm.createContext({
    R: { epoch: 1, doc: {} }, $: () => box,
    renderPage: async () => { frames.push(() => { box.scrollTop = 22; }); return true; },   // the layout's restore frame
    afterPaints: async () => { while (frames.length) frames.shift()(); },
    drawMark: () => true, contentTopOf: () => 1000, markCurrent: () => {},
  });
  vm.runInContext(between(read('index.html'), 'async function showLinkedPlace(', '/* The PDF\'s links'), context);
  const shown = await context.showLinkedPlace(2, 'x');
  while (frames.length) frames.shift()();
  assert.deepStrictEqual({ page: shown.page, quote: shown.quote }, { page: true, quote: true });
  assert.strictEqual(box.scrollTop, 800);
});

test('a question about a linked paper stores its text first, then sends', async () => {
  const html = read('index.html');
  const order = [], pet = { key: 'k', project: 'p', epoch: 0, busy: false, sessionPromise: null, referenceIdentity: null };
  let stored;
  const context = vm.createContext({ pet, held: { key: 'k' }, R: { loading: false, doc: null },
    $: () => ({ classList: { contains: () => true }, checked: false }), openPet() {}, toast() {}, setReference() {}, setAttachPage() {},
    addMsg: () => ({ prepend() {}, remove() {} }), PTFigure: { figureRequest: () => null }, aiFailure: (r) => r, aiUsageText: () => '',
    useHeldPaper: () => { context.held = null; pet.sessionPromise = Promise.resolve(); order.push('store');
      return new Promise((resolve) => { stored = () => { order.push('stored'); resolve(); }; }); },
    api: async (url) => { order.push(url); return { ok: false, reason: 'off' }; } });
  vm.runInContext(between(html, 'async function ask(question)', '/* A looked-up word'), context);
  const asking = context.ask('why?');
  await tick();
  assert.deepStrictEqual(order, ['store']);
  stored(); await asking;
  assert.deepStrictEqual(order, ['store', 'stored', '/api/qa']);
});
