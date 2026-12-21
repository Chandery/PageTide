'use strict';
// The PDF reader draws the paper's own links (owner 2026-10-28: 渲染后没有了引用跳转): citations and section references
// jump inside the paper with a way back, web addresses open outside, anything else is not a link.
const test = require('node:test'), assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path');
const L = require('../app/static/reader-links.js');
const N = require('../app/static/reader-notes.js');
const source = fs.readFileSync(path.join(__dirname, '../app/static/index.html'), 'utf8');

const flip = (r) => [r[0], 800 - r[1], r[2], 800 - r[3]];   // a viewport whose y axis points down, like pdf.js

test('internal and web links become boxes in page pixels; other annotations do not', () => {
  const boxes = L.linkBoxes([
    {subtype: 'Link', rect: [100, 700, 120, 712], dest: 'cite.vaswani2017'},
    {subtype: 'Link', rect: [50, 50, 200, 62], url: 'https://arxiv.org/abs/1706.03762'},
    {subtype: 'Link', rect: [10, 10, 30, 20], dest: [{num: 5, gen: 0}, {name: 'XYZ'}, 72, 500, null]},
    {subtype: 'Link', rect: [0, 0, 10, 10], url: 'javascript:alert(1)'},
    {subtype: 'Link', rect: [0, 0, 10, 10], unsafeUrl: 'file:///etc/passwd'},
    {subtype: 'Link', rect: [0, 0, 0.2, 10], dest: 'tiny'},
    {subtype: 'Text', rect: [0, 0, 10, 10], dest: 'x'},
  ], flip);
  assert.equal(boxes.length, 3);
  assert.deepEqual(boxes[0], {left: 100, top: 88, width: 20, height: 12, dest: 'cite.vaswani2017'});
  assert.equal(boxes[1].url, 'https://arxiv.org/abs/1706.03762');
  assert.ok(Array.isArray(boxes[2].dest));
});

test('only http(s) and mailto addresses are opened', () => {
  assert.equal(L.safeUrl('https://a.b/c'), 'https://a.b/c');
  assert.equal(L.safeUrl('mailto:a@b.c'), 'mailto:a@b.c');
  for (const bad of ['javascript:x', 'file:///x', 'data:text/html,x', '', null]) assert.equal(L.safeUrl(bad), null);
});

test('a named destination resolves to its page and the place on it', async () => {
  const ref = {num: 9, gen: 0};
  const doc = {
    getDestination: async (name) => (name === 'cite.x' ? [ref, {name: 'XYZ'}, 72, 600, null] : null),
    getPageIndex: async (r) => (r === ref ? 11 : 0),
    getPage: async () => ({view: [0, 0, 612, 792]}),
  };
  const to = await L.resolve(doc, 'cite.x', N.destTop);
  assert.equal(to.page, 12);
  assert.ok(Math.abs(to.top - (792 - 600) / 792) < 1e-4);
  assert.equal(await L.resolve(doc, 'missing', N.destTop), null);
  assert.equal(await L.resolve({getDestination: async () => { throw new Error('bad'); }}, 'x', N.destTop), null);
});

test('the reader draws links on every rendered page and moves back and forward between jumps', () => {
  assert.match(source, /src="\/reader-links\.js"/);
  assert.match(source, /drawLinks\(pageDiv, await page\.getAnnotations\(\{ intent: 'display' \}\), vp, canvas, n\)/);
  // issue #2: the hit box never paints over the letters; the blue is put on the canvas instead of a CSS blend
  const linkCss = source.match(/\.reader \.linkLayer a \{[^}]*\}/)[0];
  assert.doesNotMatch(linkCss, /background|mix-blend/);
  assert.doesNotMatch(source, /\.linkLayer[^{]*\{[^}]*mix-blend-mode/);
  assert.match(source, /if \(canvas && boxes\.length\) PTReaderLinks\.tintLetters\(canvas\.getContext\('2d'\), boxes, canvas\.width \/ vp\.width\)/);
  assert.match(source, /PTReaderLinks\.isStamp\(b\)\) a\.className = 'plain'/);
  // 后退 / 前进 sit in the toolbar, not over the page's foot
  assert.doesNotMatch(source, /id="linkBack"/);
  const bar = source.slice(source.indexOf('<div class="rbar">'), source.indexOf('<div class="rbody">'));
  assert.match(bar, /id="linkNav" hidden/);
  assert.match(bar, /id="linkPrev"[^>]*>‹ 后退</);
  assert.match(bar, /id="linkNext"[^>]*>前进 ›</);
  const follow = source.slice(source.indexOf('async function followLink'), source.indexOf('function linkStep'));
  assert.match(follow, /linkHistory\.jump\(placeHere\(\)\);\n  goToPlace\(to\.page, to\.top\)/);
  assert.match(source, /R\.path = null;\n  clearLinkHistory\(\);/);   // a new paper starts without history
  assert.match(source, /mods === 'M' && \(event\.key === '\[' \|\| event\.key === '\]'\)/);
  assert.match(source, /mods === 'A' && \(event\.key === 'ArrowLeft' \|\| event\.key === 'ArrowRight'\)/);
  const links = source.slice(source.indexOf('function drawLinks'), source.indexOf('const linkHistory'));
  assert.match(links, /a\.target = '_blank'; a\.rel = 'noreferrer'/);
});

test('the link letters are tinted on the canvas with lighten, a side stamp is left as printed', () => {
  const calls = [];
  const ctx = {
    save: () => calls.push('save'), restore: () => calls.push('restore'),
    setTransform: (...m) => calls.push(['transform', ...m]),
    fillRect: (...r) => calls.push(['fill', ctx.globalCompositeOperation, ctx.fillStyle, ...r]),
    globalCompositeOperation: 'source-over', fillStyle: '#000',
  };
  L.tintLetters(ctx, [{left: 10, top: 20, width: 15, height: 9}, {left: 5, top: 100, width: 12, height: 300}], 2);
  assert.deepEqual(calls, ['save', ['transform', 2, 0, 0, 2, 0, 0], ['fill', 'lighten', '#2b62c9', 10, 20, 15, 9], 'restore']);
  L.tintLetters(null, [{left: 0, top: 0, width: 1, height: 1}], 1);   // no canvas: nothing to do
  L.tintLetters(ctx, [], 1);
  assert.equal(calls.length, 4);
});

test('the link history goes back and forward like a browser, and a new jump drops the forward places', () => {
  const h = L.createHistory(3);
  assert.equal(h.canBack(), false); assert.equal(h.back({page: 1, fraction: 0}), null);
  h.jump({page: 2, fraction: 0.4});                       // from page 2, a citation goes to the references
  assert.deepEqual(h.back({page: 14, fraction: 0.1}), {page: 2, fraction: 0.4});
  assert.equal(h.canBack(), false); assert.equal(h.canForward(), true);
  assert.deepEqual(h.forward({page: 2, fraction: 0.45}), {page: 14, fraction: 0.1});
  assert.deepEqual(h.back({page: 14, fraction: 0.12}), {page: 2, fraction: 0.45});
  h.jump({page: 2, fraction: 0.45});                      // a new jump from here forgets the old forward place
  assert.equal(h.canForward(), false);
  for (let i = 0; i < 5; i++) h.jump({page: 3 + i, fraction: 0});
  let n = 0; while (h.back({page: 99, fraction: 0})) n++;
  assert.equal(n, 3);                                     // only the newest places are kept
  h.clear(); assert.equal(h.canBack() || h.canForward(), false);
});

// owner 2026-12-21: the references should link back too (点编号也能跳到正文引用的位置)
const item = (str, x, y, width, h = 10) => ({str, transform: [h, 0, 0, h, x, y], width, height: h});

test('a destination array names its point; unknown kinds name none', () => {
  assert.deepEqual(L.destPoint([{num: 1}, {name: 'XYZ'}, 72, 500, null]), {x: 72, y: 500});
  assert.deepEqual(L.destPoint([{num: 1}, {name: 'FitH'}, 640]), {x: null, y: 640});
  assert.deepEqual(L.destPoint([{num: 1}, {name: 'FitR'}, 10, 20, 300, 400]), {x: 10, y: 400});
  assert.deepEqual(L.destPoint([{num: 1}, {name: 'Fit'}]), {x: null, y: null});
  assert.deepEqual(L.destPoint(null), {x: null, y: null});
});

test('links are grouped by the place they point to; a citation broken over two lines counts once', () => {
  const to1 = {page: 9, x: 72, y: 700}, to2 = {page: 9, x: 72, y: 680};
  const groups = L.groupTargets([
    {page: 1, rect: [300, 600, 320, 610], to: to1},
    {page: 1, rect: [330, 600, 345, 610], to: to2},
    {page: 2, rect: [500, 400, 540, 410], to: to1},        // the end of a line…
    {page: 2, rect: [72, 388, 80, 398], to: to1},          // …and the start of the next: one citation
    {page: 4, rect: [100, 100, 120, 110], to: {page: 9, x: 72.2, y: 700.3}},   // the same place, rounded
    {page: 4, rect: [0, 0, 1, 1], to: {page: 5, x: null, y: null}},             // no line to put a label on
  ]);
  assert.equal(groups.length, 2);
  const g1 = groups.find((g) => g.y === 700);
  assert.deepEqual(g1.sources.map((s) => s.page), [1, 2, 4]);
  assert.deepEqual(groups.find((g) => g.y === 680).sources.map((s) => s.page), [1]);
});

test('the label of the entry under a target point is found: a bracket number, a dotted number or the first word', () => {
  const items = [
    item('References', 72, 720, 60, 13),
    item('[1] A. Author. A study of decentralised finance.', 72, 690, 240),
    item('[2] B. Writer. Consensus mechanisms compared.', 72, 674, 230),
    item('12. C. Third. Numbered style.', 320, 690, 150),
    item('Vaswani, A. Attention is all you need.', 320, 600, 180),
  ];
  const r1 = L.labelRect(items, {x: 72, y: 702});
  assert.equal(r1[0], 72); assert.ok(Math.abs(r1[2] - (72 + 3 * 240 / '[1] A. Author. A study of decentralised finance.'.length)) < 1e-6);
  assert.ok(r1[1] < 690 && r1[3] === 700);
  assert.equal(L.labelRect(items, {x: 72, y: 686})[1], 674 - 2.5);           // the next entry, not the one above
  const r12 = L.labelRect(items, {x: 318, y: 701});                          // right column, "12."
  assert.equal(r12[0], 320); assert.ok(Math.abs(r12[2] - (320 + 3 * 150 / '12. C. Third. Numbered style.'.length)) < 1e-6);
  const rv = L.labelRect(items, {x: 320, y: 611});                           // author-year: the first word
  assert.ok(Math.abs(rv[2] - (320 + 'Vaswani,'.length * 180 / 'Vaswani, A. Attention is all you need.'.length)) < 1e-6);
  assert.equal(L.labelRect(items, {x: 72, y: 300}), null);                   // nothing starts there (a figure)
  // author-year: the first author with initials, also when the initials are a run of their own
  const authors = [item('A.', 72, 500, 8), item('Vaswani, N. Shazeer, and N. Parmar. Attention is all you need.', 82, 500, 300),
                   item('Brown, T. B., Mann, B. Language models are few-shot learners.', 72, 480, 280)];
  const av = L.labelRect(authors, {x: 72, y: 511}, 'ref');
  assert.equal(av[0], 72); assert.ok(Math.abs(av[2] - (82 + 'Vaswani'.length * 300 / authors[1].str.length)) < 1e-6);
  assert.ok(Math.abs(L.labelRect(authors, {x: 72, y: 491}, 'ref')[2] - (72 + 5 * 280 / authors[2].str.length)) < 1e-6);
  assert.ok(Math.abs(L.labelRect(authors, {x: 72, y: 511})[2] - 80) < 1e-6);   // not a reference: the label only
  const heading = [item('Training details', 62, 442, 95, 13), item('more body text', 62, 420, 70)];
  assert.deepEqual(L.labelRect(heading, {x: 62, y: 478}, 'run'), [62, 442 - 3.25, 157, 455]);   // a heading without its number
  assert.equal(L.labelRect(items, {x: 72, y: null}), null);
  assert.ok(L.overlaps([0, 0, 10, 10], [5, 5, 15, 15]));
  assert.ok(!L.overlaps([0, 0, 10, 10], [10, 0, 20, 10]));
});

test('the line around a citation is its own column, cut around the citation', () => {
  const items = [
    item('Left column text that is not ours.', 72, 500, 230),
    item('Bridges move assets between chains', 320, 500, 160),
    item('[4]', 482, 500, 12),
    item(' and add trust assumptions.', 494, 500, 110),
  ];
  assert.equal(L.lineAround(items, [482, 498, 494, 509]), 'Bridges move assets between chains [4] and add trust assumptions.');
  const cut = L.lineAround(items, [482, 498, 494, 509], 30);
  assert.ok(cut.includes('[4]') && cut.length <= 32, cut);
  assert.equal(L.lineAround([], [0, 0, 1, 1]), '');
});

test('the reader builds back links once a paper is open and draws them on every page as rendered', () => {
  assert.match(source, /buildOutline\(doc, current\);\n    buildBackLinks\(doc, current\);/);
  assert.match(source, /R\.backLinks = null; R\.texts = new Map\(\);\n  closeCitePop\(\);/);   // a new paper starts without them
  const draw = source.slice(source.indexOf('function drawLinks'), source.indexOf('async function buildBackLinks'));
  assert.match(draw, /pageDiv\.linkView = \{ vp, canvas, n \}/);
  assert.match(draw, /pageDiv\.appendChild\(layer\);\n  drawBackLinks\(pageDiv\);/);   // also on a page with no links of its own
  const build = source.slice(source.indexOf('async function buildBackLinks'), source.indexOf('async function pageText'));
  assert.match(build, /if \(L\.safeUrl\(a\.url\) \|\| a\.dest == null\) continue;/);           // web addresses have no way back
  assert.match(build, /some\(\(r\) => L\.overlaps\(r, rect\)\)\) continue;/);
  assert.match(build, /kind = L\.targetKind\(t\.name, L\.textAt\(await pageText\(s\.page\), s\.rect\)\);/);
  assert.match(build, /kind\.kind === 'page' \? null/);
  assert.match(build, /kind\.kind === 'ref' \? L\.labelRect\(items, t, 'ref'\)/);
  assert.match(build, /L\.numberRect\(items, t, kind\.num, kind\.kind === 'foot'\) \|\| L\.labelRect\(items, t, 'run'\)/);
  assert.match(build, /: L\.captionRect\(items, t, kind\.kind, kind\.num\);/);                  // a label that is a link already
  assert.match(build, /for \(const pg of document\.querySelectorAll\('#readerPages \.pgwrap \.pg'\)\) drawBackLinks\(pg\);/);
  const back = source.slice(source.indexOf('function drawBackLinks'), source.indexOf('let citePopFrom'));
  assert.match(back, /if \(b\.t\.sources\.length === 1\) jumpToCitation\(b\.t\.sources\[0\]\); else openCitePop\(b\.t, a\);/);
  assert.match(back, /linkHistory\.jump\(placeHere\(\)\); markLinkNav\(\);/);                  // 后退 returns to the reference
  assert.match(back, /glow\.className = 'linkflash'/);
  assert.match(source, /<div id="citePop" role="dialog" aria-label="正文中引用它的位置"><\/div>/);
  assert.match(source, /else if \(\$\('#citePop'\)\.classList\.contains\('show'\)\) \{ const from = citePopFrom; closeCitePop\(\);/);
  assert.match(source, /line\.setAttribute\('data-no-i18n', ''\)/);   // the paper's words are not translated
});

// owner 2026-12-21: a figure's or table's back link belongs on "Fig. 1", not on part of the first word under the anchor
test('what a target is comes from its name or the words just before the citation', () => {
  assert.deepEqual(L.targetKind('figure.3', {before: 'as shown in Figure ', inside: '3'}), {kind: 'fig', num: '3'});
  assert.deepEqual(L.targetKind(null, {before: 'see Fig. ', inside: '1'}), {kind: 'fig', num: '1'});
  assert.deepEqual(L.targetKind(null, {before: 'in ', inside: 'Table 2'}), {kind: 'table', num: '2'});
  assert.deepEqual(L.targetKind(null, {before: 'TABLE ', inside: 'II'}), {kind: 'table', num: 'II'});   // IEEE numbering
  assert.deepEqual(L.targetKind(null, {before: 'Eq. ', inside: '(3)'}), {kind: 'eq', num: '3'});
  assert.deepEqual(L.targetKind('equation.3.1', {before: 'by ', inside: '(3.1)'}), {kind: 'eq', num: '3.1'});
  assert.deepEqual(L.targetKind(null, {before: '如', inside: '图 2'}), {kind: 'fig', num: '2'});
  assert.deepEqual(L.targetKind('table.4', {before: 'and ', inside: 'x'}), {kind: 'table', num: null});
  assert.deepEqual(L.targetKind('cite.x', {before: 'chains ', inside: '[1]'}), {kind: 'ref', num: null});   // a reference
  assert.deepEqual(L.targetKind(null, {before: 'language (', inside: 'Brown et al., 2020'}), {kind: 'ref', num: null});
  assert.deepEqual(L.targetKind(null, {before: 'Table 1 of [', inside: '12'}), {kind: 'ref', num: null});   // a reference cited near a table
  assert.deepEqual(L.targetKind(null, {before: 'chains [4, ', inside: '5'}), {kind: 'ref', num: null});
  assert.deepEqual(L.targetKind('section.3', {before: 'Section ', inside: '3'}), {kind: 'num', num: '3'});
  assert.deepEqual(L.targetKind('appendix.C', {before: 'Appendix ', inside: 'C.'}), {kind: 'num', num: 'C'});
  assert.deepEqual(L.targetKind('Hfootnote.2', {before: 'frame', inside: ' '}), {kind: 'foot', num: '2'});
  assert.deepEqual(L.targetKind('page.10', {before: '540, 2023. ', inside: '10'}), {kind: 'page', num: null});   // biblatex back-references
  assert.equal(L.targetKind(null, {before: 'see the ', inside: 'appendix'}), null);
});

test('a figure-like target links back from its caption label or equation tag, never from a stray word', () => {
  const items = [
    item('Some text drawn inside the figure', 80, 600, 120),
    item('Figure 3: Results of the run.', 72, 400, 150),
    item('Table', 72, 300, 25), item('2', 99, 300, 5), item(': numbers', 104, 300, 40),   // the label in two runs
    item('x = y + 1', 150, 200, 40), item('(3)', 500, 200, 15),
  ];
  const fig = L.captionRect(items, {x: 72, y: 640}, 'fig', '3');
  assert.equal(fig[0], 72); assert.ok(Math.abs(fig[2] - (72 + 'Figure 3'.length * 150 / 'Figure 3: Results of the run.'.length)) < 1e-6);
  assert.deepEqual(L.captionRect(items, {x: 72, y: 640}, 'fig', null), fig);                 // nearest label under the anchor
  assert.deepEqual(L.captionRect(items, {x: 72, y: 320}, 'table', '2'), [72, 297.5, 104, 310]);
  assert.deepEqual(L.captionRect(items, {x: 72, y: 215}, 'eq', '3'), [500, 197.5, 515, 210]);
  assert.deepEqual(L.captionRect(items, {x: 72, y: 640}, 'fig', '4'), fig);   // a misread number: the nearest caption below
  assert.equal(L.captionRect([items[0]], {x: 72, y: 640}, 'fig', '3'), null);                 // no caption at all: no link
  assert.equal(L.captionRect(items, {x: 72, y: 700}, 'eq', '3'), null);                       // too far from its anchor
  assert.deepEqual(L.textAt(items, [99, 298, 104, 309]), {before: 'Table ', inside: '2'});
  // a caption beside a body line of the other column, at nearly the same height: the two merge into one text line
  const twoCols = [item('ment, CoinRun (Cobbe et al., 2020), and com-', 62, 415, 229, 11), item('Table 2', 305, 418, 35, 11),
                   item(' | Latent action model results.', 340, 418, 140, 11)];
  assert.deepEqual(L.captionRect(twoCols, {x: 305, y: 434}, 'table', '2'), [305, 418 - 2.75, 340, 429]);
});

test('a heading or footnote links back from its printed number', () => {
  const items = [item('C.2 Training details', 62, 440, 110, 12), item('2When the frames are long', 62, 80, 120, 8),
                 item('3.2', 300, 440, 15, 12), item(' Results', 315, 440, 40, 12)];
  const c2 = L.numberRect(items, {x: 62, y: 460}, 'C.2');
  assert.equal(c2[0], 62); assert.ok(Math.abs(c2[2] - (62 + 3 * 110 / 20)) < 1e-6);
  assert.deepEqual(L.numberRect(items, {x: 300, y: 460}, '3.2'), [300, 437, 315, 452]);
  assert.equal(L.numberRect(items, {x: 62, y: 95}, '2'), null);                // "2When" is not the heading "2"…
  const mark = L.numberRect(items, {x: 62, y: 95}, '2', true);                // …but is footnote 2
  assert.equal(mark[0], 62); assert.ok(Math.abs(mark[2] - (62 + 120 / 25)) < 1e-6);
  assert.equal(L.numberRect(items, {x: 62, y: 300}, 'C.2'), null);             // far from the anchor
});
