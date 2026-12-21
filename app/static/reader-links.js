/* The PDF's own links over the reader's pages: a citation or a "Section 3" reference jumps to its place in the paper,
   a web address opens in the browser. pdf.js only reports them (page.getAnnotations); the reader draws one transparent
   box per link over the text layer, and keeps where jumps started so 后退 / 前进 can move between those places. */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.PTReaderLinks = api;
})(typeof window !== 'undefined' ? window : this, function () {
  'use strict';

  /* A web address the reader may open: http(s) and mailto only, never javascript: or file:. */
  function safeUrl(url) {
    const s = String(url || '').trim();
    return /^(https?:\/\/|mailto:)/i.test(s) ? s : null;
  }

  /* annotations: page.getAnnotations() items; toView: PDF rect -> [x1, y1, x2, y2] in page pixels (viewport order may
     be flipped). Returns [{left, top, width, height, url} | {..., dest}] for the links that go somewhere. */
  function linkBoxes(annotations, toView) {
    const out = [];
    for (const a of annotations || []) {
      if (!a || a.subtype !== 'Link' || !Array.isArray(a.rect)) continue;
      const url = safeUrl(a.url);
      const dest = a.dest != null && (typeof a.dest === 'string' || Array.isArray(a.dest)) ? a.dest : null;
      if (!url && dest == null) continue;
      const [x1, y1, x2, y2] = toView(a.rect);
      const box = {left: Math.min(x1, x2), top: Math.min(y1, y2), width: Math.abs(x2 - x1), height: Math.abs(y2 - y1)};
      if (!(box.width >= 1 && box.height >= 1)) continue;
      out.push(url ? {...box, url} : {...box, dest});
    }
    return out;
  }

  /* A link's destination -> {page, top} (top: fraction from the page top, or null), or null when it cannot be found.
     destTop: PTReaderNotes.destTop, which the outline already uses for the same kind of destination. */
  async function resolve(doc, dest, destTop) {
    try {
      const d = typeof dest === 'string' ? await doc.getDestination(dest) : dest;
      if (!Array.isArray(d) || d[0] == null) return null;
      const index = typeof d[0] === 'number' ? d[0] : await doc.getPageIndex(d[0]);
      const page = index + 1;
      return {page, top: destTop(d, (await doc.getPage(page)).view)};
    } catch (e) { return null; }
  }

  /* A tall side stamp (arXiv's vertical identifier) is a link too, but its letters stay as printed. */
  function isStamp(b) { return b.height > 2 * b.width && b.height > 60; }

  /* The link's own letters turn blue, like a link on a web page: a blue fill composited with "lighten" on the page
     canvas colours the dark letters under it and leaves the white paper white. This is done on the canvas, not with a
     CSS blend over it: WebKit does not always blend an element with a canvas below it (issue #2, macOS 15), and the
     fill then covered the letters as a solid block. boxes: linkBoxes() in CSS pixels; scale: canvas pixels per CSS pixel. */
  function tintLetters(ctx, boxes, scale) {
    if (!ctx || !boxes?.length) return;
    ctx.save();
    ctx.setTransform(scale, 0, 0, scale, 0, 0);
    ctx.globalCompositeOperation = 'lighten';
    ctx.fillStyle = '#2b62c9';
    for (const b of boxes) if (!isStamp(b)) ctx.fillRect(b.left, b.top, b.width, b.height);
    ctx.restore();
  }

  /* Where link jumps have gone, like a browser's history: 后退 returns to the place a jump started from, 前进 goes
     again to where 后退 left. A place is {page, fraction} (fraction of the page height at the top of the view), so it
     survives a zoom. A new jump drops the forward places. */
  function createHistory(limit = 50) {
    let back = [], forward = [];
    return {
      jump(from) { back.push(from); if (back.length > limit) back.shift(); forward = []; },
      back(here) { if (!back.length) return null; forward.push(here); return back.pop(); },
      forward(here) { if (!forward.length) return null; back.push(here); return forward.pop(); },
      canBack: () => back.length > 0,
      canForward: () => forward.length > 0,
      clear() { back = []; forward = []; },
    };
  }

  /* ---------------------------------------------------------------- back links
     A PDF links a citation to its reference, never the reference back to its citations. The reader builds that
     direction itself: every internal link is grouped by the place it points to, and at that place (a reference entry,
     a footnote, a heading) the entry's label ("[12]", "12.", or its first word) becomes a link back to each citation. */

  /* A resolved destination array -> the point it names in PDF space ({x, y}, either may be null). */
  function destPoint(d) {
    const kind = d && d[1] && d[1].name, num = (v) => (typeof v === 'number' ? v : null);
    if (kind === 'XYZ') return {x: num(d[2]), y: num(d[3])};
    if (kind === 'FitH' || kind === 'FitBH') return {x: null, y: num(d[2])};
    if (kind === 'FitR') return {x: num(d[2]), y: num(d[5])};
    if (kind === 'FitV' || kind === 'FitBV') return {x: num(d[2]), y: null};
    return {x: null, y: null};
  }

  /* links: [{page, rect (PDF space), to: {page, x, y}}] in reading order -> [{page, x, y, sources: [{page, rect}]}].
     A citation broken over two lines is two link rectangles one after the other with one target: it counts once. */
  function groupTargets(links) {
    const byKey = new Map();
    let last = null;
    for (const l of links || []) {
      if (!l || !l.to || l.to.y == null) { last = null; continue; }
      const key = `${l.to.page}:${l.to.x == null ? '-' : Math.round(l.to.x)}:${Math.round(l.to.y)}`;
      let t = byKey.get(key);
      if (!t) byKey.set(key, (t = {page: l.to.page, x: l.to.x, y: l.to.y, name: l.name || null, sources: []}));
      const prev = last && last.key === key && last.page === l.page ? last : null;
      if (!(prev && Math.abs(prev.rect[1] - l.rect[1]) < 20)) t.sources.push({page: l.page, rect: l.rect});
      last = {key, page: l.page, rect: l.rect};
    }
    return [...byKey.values()];
  }

  const LABEL = /^(\[[^\]\s]{1,12}\]|\(\d{1,4}\)|\d{1,4}[.)]?(?=\s|$)|\S{1,40})/;
  // An author-year entry: its first author, with initials ("A. Vaswani", "Vaswani", "Brown").
  const AUTHOR = /^(\[[^\]\s]{1,12}\]|\(\d{1,4}\)|\d{1,4}[.)]?(?=\s|$)|(?:\p{Lu}\.[\s-]*){0,3}[^\s,;:(\[]{1,40})/u;

  /* The entry a target point names: the first text run on the line just under the point (at or right of its x), and of
     it only the label. mode 'ref' (a bibliography entry) also takes an author's name; mode 'run' takes the whole run (a
     heading printed without its number). -> [x0, y0, x1, y1] in PDF space, or null when no text starts there. */
  function labelRect(items, point, mode = 'label') {
    if (!point || point.y == null) return null;
    let best = null;
    for (const seg of segments(items)) {
      const h = seg.h, top = seg.base + h;
      if (top > point.y + 0.6 * h || top < point.y - 2.2 * h) continue;   // the line just under the point
      seg.chars.forEach((c, i) => {
        if (!c.s || !c.ch.trim() && !seg.text.slice(i).trim()) return;
        const lead = seg.text.slice(i).match(/^\s*/)[0].length, x = seg.chars[i + lead]?.x0;
        if (x == null || (point.x != null && x < point.x - 0.5 * h)) return;
        const better = !best || top > best.top + 0.5 * best.h || (Math.abs(top - best.top) <= 0.5 * best.h && x < best.x);
        if (better) best = {seg, i: i + lead, x, top, h};
      });
    }
    if (!best) return null;
    let len;
    if (mode === 'run') {
      let j = best.i + 1;
      while (j < best.seg.chars.length && !best.seg.chars[j].s) j++;
      len = Math.max(1, best.seg.text.slice(best.i, j).trimEnd().length);
    } else {
      const m = best.seg.text.slice(best.i).match(mode === 'ref' ? AUTHOR : LABEL);
      len = Math.max(1, m ? m[0].trimEnd().length : 1);
    }
    const last = best.seg.chars[best.i + len - 1];
    const c = best.seg.chars[best.i];
    return [best.x, c.b - 0.25 * c.h, last.x1, c.b + c.h];
  }

  function overlaps(a, b) { return a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]; }

  /* The text line a citation sits in, cut to about `max` characters around it, for telling several citations apart.
     Items on the same baseline split into columns at a wide gap; only the citation's own column is used. */
  function lineAround(items, rect, max = 80) {
    const mid = (rect[1] + rect[3]) / 2;
    const line = (items || []).filter((it) => it && typeof it.str === 'string' && Array.isArray(it.transform)
      && it.transform[5] <= mid + 2 && it.transform[5] + Math.abs(it.height || it.transform[3] || 10) >= mid - 2)
      .sort((a, b) => a.transform[4] - b.transform[4]);
    if (!line.length) return '';
    const cols = [[line[0]]];
    for (let i = 1; i < line.length; i++) {
      const p = line[i - 1], gap = line[i].transform[4] - (p.transform[4] + (p.width || 0));
      if (gap > 1.5 * (Math.abs(p.height || p.transform[3]) || 10)) cols.push([]);   // a column gutter, wider than any word gap
      cols[cols.length - 1].push(line[i]);
    }
    const col = cols.find((c) => c[0].transform[4] <= rect[2] && c[c.length - 1].transform[4] + (c[c.length - 1].width || 0) >= rect[0]) || cols[0];
    let text = '', at = 0;
    for (const it of col) {
      if (it.transform[4] <= rect[0]) at = text.length + Math.round((rect[0] - it.transform[4]) / Math.max(1, it.width || 1) * it.str.length);
      text += (text && !/\s$/.test(text) && !/^\s/.test(it.str) ? ' ' : '') + it.str;
    }
    text = text.replace(/\s+/g, ' ').trim();
    if (text.length <= max) return text;
    const start = Math.max(0, Math.min(text.length - max, at - Math.round(max * 0.6)));
    return (start > 0 ? '…' : '') + text.slice(start, start + max).trim() + (start + max < text.length ? '…' : '');
  }

  /* ------------------------------------------------ figures, tables, algorithms, equations
     A link to a figure points at the top of the float, above the picture: the text there is part of the figure, or the
     caption's first word. Their back link belongs on the caption's label ("Fig. 3", "Table II", "Algorithm 1") or, for an
     equation, on its tag "(3)". What a target is comes from the destination's name (LaTeX: figure.3, table.2,
     equation.3.1) or from the words just before the citation ("Fig. 3", "Table 2", "Eq. (3)"). */

  const NUM = String.raw`[A-Z]?\d+[A-Za-z]?(?:[.\-]\d+)*|[IVXLC]+`;
  const WORDS = {
    fig: String.raw`fig(?:ure)?s?\.?|图`,
    table: String.raw`tab(?:le)?s?\.?|表`,
    alg: String.raw`alg(?:orithm)?s?\.?|算法`,
    eq: String.raw`eqs?\.?|equations?|式|公式`,
  };

  /* The characters of the text lines, each with its x span, split into columns at a wide gap. -> [{chars, base, h}] */
  function segments(items) {
    const rows = [];
    for (const it of items || []) {
      if (!it || typeof it.str !== 'string' || !it.str || !Array.isArray(it.transform)) continue;
      const h = Math.abs(it.height || it.transform[3]) || 10, base = it.transform[5];
      let row = rows.find((r) => Math.abs(r.base - base) < 0.4 * Math.min(h, r.h));
      if (!row) rows.push((row = {base, h, items: []}));
      row.items.push(it);
    }
    const out = [];
    for (const row of rows) {
      row.items.sort((a, b) => a.transform[4] - b.transform[4]);
      let seg = null, end = -Infinity;
      for (const it of row.items) {
        const x = it.transform[4], w = it.width || 0, per = w / it.str.length;
        if (!seg || x - end > 1.5 * row.h) out.push((seg = {chars: [], base: row.base, h: row.h}));
        else if (x - end > 0.15 * row.h && seg.chars.length && seg.chars[seg.chars.length - 1].ch !== ' ') seg.chars.push({ch: ' ', x0: end, x1: x});
        for (let i = 0; i < it.str.length; i++) seg.chars.push({ch: it.str[i], x0: x + i * per, x1: x + (i + 1) * per, s: i === 0, b: it.transform[5], h: Math.abs(it.height || it.transform[3]) || 10});
        end = Math.max(end, x + w);
      }
    }
    for (const seg of out) seg.text = seg.chars.map((c) => c.ch).join('');
    return out;
  }

  /* The citation's own text and the words just before it on its line. */
  function textAt(items, rect) {
    const mid = (rect[1] + rect[3]) / 2;
    for (const seg of segments(items)) {
      if (seg.base > mid + 2 || seg.base + seg.h < mid - 2) continue;
      const inside = seg.chars.filter((c) => (c.x0 + c.x1) / 2 >= rect[0] && (c.x0 + c.x1) / 2 <= rect[2]);
      if (!inside.length) continue;
      const before = seg.chars.filter((c) => (c.x0 + c.x1) / 2 < rect[0]).slice(-24);
      return {before: before.map((c) => c.ch).join(''), inside: inside.map((c) => c.ch).join('')};
    }
    return {before: '', inside: ''};
  }

  /* What a link target is: {kind: 'fig' | 'table' | 'alg' | 'eq', num} or null (a reference, a footnote, a heading). */
  function targetKind(name, cited) {
    const {before = '', inside = ''} = cited || {};
    const text = (before + inside).replace(/\s+/g, ' ');
    if (/^page\.\d+$/i.test(String(name || ''))) return {kind: 'page', num: null};   // biblatex "cited on page N": not a place
    const foot = String(name || '').match(/footnote\.?(\d+)$/i);
    if (foot) return {kind: 'foot', num: foot[1]};
    for (const [kind, words] of Object.entries(WORDS)) {
      const m = text.match(new RegExp(String.raw`(?:^|[^A-Za-z])(?:${words})\s*~?\s*[(（]?\s*(${NUM})\s*[)）]?\s*$`, 'i'));
      if (m && m[1] && inside.trim()) return {kind, num: m[1]};
    }
    const tag = inside.trim().match(/^[(（]\s*(\d+(?:\.\d+)*[a-z]?)\s*[)）]$/);
    const named = String(name || '').match(/^(sub)?(figure|fig|table|tab|algocf|algorithm|alg|equation|eq|amsmath)[.:_]/i);
    const kindOf = named && {figure: 'fig', fig: 'fig', table: 'table', tab: 'table', algocf: 'alg', algorithm: 'alg', alg: 'alg',
      equation: 'eq', eq: 'eq', amsmath: 'eq'}[named[2].toLowerCase()];
    if (tag && (!kindOf || kindOf === 'eq')) return {kind: 'eq', num: tag[1]};
    if (kindOf) {
      const num = inside.trim().match(new RegExp(String.raw`(${NUM})\s*[)）.,]?$`));
      return {kind: kindOf, num: num ? num[1] : null};
    }
    if (/^cite[.:]/i.test(String(name || '')) || /et al|\b(?:1[89]|20)\d\d[a-z]?\b/.test(text)) return {kind: 'ref', num: null};
    if (/\[[^\]]*$/.test(before) || /^\s*\[/.test(inside)) return {kind: 'ref', num: null};   // inside [ ]: a numbered reference
    // a heading cited by its number ("Appendix C", "Sec. 3.2"): the number where it is printed
    const label = inside.trim().replace(/\.$/, '');
    if (/^(?:[A-Z](?:\.\d+)*|\d+(?:\.\d+)*)$/.test(label)) return {kind: 'num', num: label};
    return null;
  }

  /* The caption label (or equation tag) of a figure-like target on its page -> [x0, y0, x1, y1], or null when the page
     has none that fits: better no back link than one on a stray word. A known number must match; without one the
     nearest label under the point is taken. */
  function captionRect(items, point, kind, num) {
    if (!point || point.y == null || !WORDS[kind]) return null;
    const want = num == null ? null : String(num).toLowerCase();
    const label = kind === 'eq'
      ? /^\s*[(（]\s*(\d+(?:\.\d+)*[a-z]?)\s*[)）]/
      : new RegExp(String.raw`^\s*(?:${WORDS[kind].replace(/s\?/g, '')})\s*(${NUM})(?![A-Za-z\d])`, 'i');
    let best = null;
    for (const seg of segments(items)) {
      const top = seg.base + seg.h, below = top <= point.y + 1.5 * seg.h;   // a caption may sit level with its anchor
      if (want == null && !below) continue;
      if (kind === 'eq' && Math.abs(top - point.y) > 160) continue;   // a tag far from its anchor is another equation's
      const dist = Math.abs(point.y - top) + (below ? 0 : 1000);
      if (best && dist >= best.dist) continue;
      for (let i = 0; i < seg.chars.length; i++) {   // at the start of a text run: two columns can share one line
        if (!seg.chars[i].s) continue;
        const m = seg.text.slice(i).match(label);
        if (!m || (want != null && m[1].toLowerCase() !== want)) continue;
        const start = i + m[0].match(/^\s*/)[0].length, end = i + m[0].trimEnd().length;
        const c = seg.chars[start];   // the run's own baseline: a merged line keeps the other column's
        best = {dist, rect: [c.x0, c.b - 0.25 * c.h, seg.chars[end - 1].x1, c.b + c.h]};
        break;
      }
    }
    if (!best && want != null) return captionRect(items, point, kind, null);   // "Tab. 11" read as "Tab. 1": the nearest one
    return best ? best.rect : null;
  }

  /* A footnote or heading's own number ("2", "C", "3.2") printed at the target -> [x0, y0, x1, y1], or null. */
  function numberRect(items, point, num, foot = false) {   // foot: a footnote mark may run into its first word ("2When")
    if (!point || point.y == null || !num) return null;
    const re = new RegExp(String.raw`^\s*(${String(num).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')})(?!${foot ? '\\d' : '[A-Za-z\\d]'})`);
    let best = null;
    for (const seg of segments(items)) {
      for (let i = 0; i < seg.chars.length; i++) {
        const c0 = seg.chars[i];
        if (!c0.s) continue;
        const top = c0.b + c0.h;
        if (top > point.y + c0.h || top < point.y - 3 * c0.h) continue;
        const m = seg.text.slice(i).match(re);
        if (!m) continue;
        const start = i + m[0].length - m[1].length, c = seg.chars[start], end = seg.chars[i + m[0].length - 1];
        const score = Math.abs(top - point.y) + (point.x == null ? 0 : 0.05 * Math.abs(c.x0 - point.x));
        if (!best || score < best.score) best = {score, rect: [c.x0, c.b - 0.25 * c.h, end.x1, c.b + c.h]};
      }
    }
    return best ? best.rect : null;
  }

  return {safeUrl, linkBoxes, resolve, isStamp, tintLetters, createHistory, numberRect,
          destPoint, groupTargets, labelRect, overlaps, lineAround, segments, textAt, targetKind, captionRect};
});
