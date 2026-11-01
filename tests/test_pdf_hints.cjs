'use strict';
// Reading the first pages of a PDF for an identifier or a title: the shared reader behind project creation and
// library import. A fake pdf.js stands in for the library, so this checks what is read and what is passed on.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function load() {
  const context = vm.createContext({ module: { exports: {} }, setTimeout, clearTimeout, Promise, Uint8Array });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../app/static/pdf-hints.js'), 'utf8'), context);
  return context.module.exports;
}
const H = load();
const plain = (value) => JSON.parse(JSON.stringify(value));

function fakeLib({ pages = 3, failOn = null, info = { Title: 'A real looking title' } } = {}) {
  const log = { read: [], destroyed: 0, data: null };
  const doc = {
    numPages: pages,
    async getPage(n) {
      log.read.push(n);
      if (failOn === n) throw new Error('bad page');
      return {
        getViewport: () => ({ height: 800 }),
        async getTextContent() {
          return { items: [{ str: `page ${n} text`, transform: [1, 0, 0, 12, 0, 700], height: 12 },
            { str: '  ', transform: [1, 0, 0, 12, 0, 650], height: 12 }] };
        },
      };
    },
    async getMetadata() { return { info }; },
    destroy() { log.destroyed += 1; },
  };
  return { log, lib: { getDocument(options) { log.data = options; return { promise: Promise.resolve(doc) }; } } };
}
const file = (name = 'x.pdf') => ({ name, async arrayBuffer() { return new ArrayBuffer(8); } });

test('only the first two pages are read, and the first page supplies the title candidates', async () => {
  const { lib, log } = fakeLib();
  let received = null;
  const reader = H.create(async () => lib, (input) => { received = input; return { arxiv: null, doi: null, titles: [] }; });
  await reader.extractHints(file('paper.pdf'));
  assert.deepEqual(plain(log.read), [1, 2]);
  assert.deepEqual(plain(received.pageTexts), ['page 1 text   ', 'page 2 text   ']);
  assert.equal(received.pageHeight, 800);
  assert.deepEqual(plain(received.items), [{ str: 'page 1 text', height: 12, y: 100 }]);   // blank runs dropped, y from the top
  assert.equal(received.filename, 'paper.pdf');
  assert.equal(received.info.Title, 'A real looking title');
});

test('the document is released whether reading worked or not', async () => {
  const ok = fakeLib();
  await H.create(async () => ok.lib, () => ({})).extractHints(file());
  assert.equal(ok.log.destroyed, 1);
  const bad = fakeLib({ failOn: 2 });
  await assert.rejects(H.create(async () => bad.lib, () => ({})).extractHints(file()), /bad page/);
  assert.equal(bad.log.destroyed, 1);
});

test('a one-page PDF is read once and metadata that cannot be read is optional', async () => {
  const { lib, log } = fakeLib({ pages: 1 });
  lib.getDocument = ((original) => (options) => { const out = original(options); out.promise = out.promise.then((doc) => { doc.getMetadata = async () => { throw new Error('no metadata'); }; return doc; }); return out; })(lib.getDocument);
  let received = null;
  await H.create(async () => lib, (input) => { received = input; return {}; }).extractHints(file());
  assert.deepEqual(plain(log.read), [1]);
  assert.equal(received.info, null);
});

test('the PDF bytes are given to pdf.js with the bundled fonts', async () => {
  const { lib, log } = fakeLib();
  await H.create(async () => lib, () => ({})).extractHints(file());
  assert.ok(log.data.data instanceof Uint8Array);
  assert.equal(log.data.standardFontDataUrl, '/vendor/pdfjs/standard_fonts/');
});

// An older Chinese PDF: its font is STSong-Light with the UniGB-UCS2-H encoding, not embedded and with no ToUnicode
// map. Built here (the repository ignores *.pdf).
function cmapOnlyPdf(title) {
  const hex = (text) => Buffer.from(text, 'utf16le').swap16().toString('hex').toUpperCase();
  const content = `BT /F1 22 Tf 72 720 Td <${hex(title)}> Tj ET\n`;
  const objects = [
    '<< /Type /Catalog /Pages 2 0 R >>',
    '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>',
    `<< /Length ${content.length} >>\nstream\n${content}endstream`,
    '<< /Type /Font /Subtype /Type0 /BaseFont /STSong-Light /Encoding /UniGB-UCS2-H /DescendantFonts [6 0 R] >>',
    '<< /Type /Font /Subtype /CIDFontType0 /BaseFont /STSong-Light /CIDSystemInfo << /Registry (Adobe) /Ordering (GB1) /Supplement 2 >> /FontDescriptor 7 0 R /DW 1000 >>',
    '<< /Type /FontDescriptor /FontName /STSong-Light /Flags 6 /FontBBox [-25 -254 1000 880] /ItalicAngle 0 /Ascent 880 /Descent -120 /CapHeight 880 /StemV 93 >>',
  ];
  let out = '%PDF-1.4\n';
  const offsets = objects.map((body, i) => { const at = out.length; out += `${i + 1} 0 obj\n${body}\nendobj\n`; return at; });
  const xref = out.length;
  out += `xref\n0 ${objects.length + 1}\n0000000000 65535 f \n${offsets.map((o) => `${String(o).padStart(10, '0')} 00000 n \n`).join('')}`;
  out += `trailer\n<< /Size ${objects.length + 1} /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;
  return new Uint8Array(Buffer.from(out, 'latin1'));
}

// The bundled pdf.js reads such a page only with the bundled character maps.
test('a Chinese PDF with a non-embedded font is read with the bundled character maps', async () => {
  const vendor = path.join(__dirname, '../app/static/vendor/pdfjs/');
  for (const name of ['UniGB-UCS2-H.bcmap', 'Adobe-GB1-UCS2.bcmap', 'UniCNS-UCS2-H.bcmap', 'UniJIS-UCS2-H.bcmap', 'UniKS-UCS2-H.bcmap', 'LICENSE'])
    assert.ok(fs.existsSync(path.join(vendor, 'cmaps', name)), name);
  const { pathToFileURL } = require('node:url');   // Windows: a module is imported by file:// URL, never by D:\ path
  const pdfjs = await import(pathToFileURL(path.join(vendor, 'pdf.min.mjs')).href);
  pdfjs.GlobalWorkerOptions.workerSrc = pathToFileURL(path.join(vendor, 'pdf.worker.min.mjs')).href;
  const data = () => cmapOnlyPdf('基于深度学习的图像识别方法研究');
  const text = async (options) => {
    const doc = await pdfjs.getDocument({ data: data(), verbosity: 0, ...options }).promise;
    try { return (await (await doc.getPage(1)).getTextContent()).items.map((i) => i.str).join(''); } finally { doc.destroy(); }
  };
  assert.equal(await text({}), '');   // what the reader got before the maps were bundled
  assert.match(await text({ cMapUrl: path.join(vendor, 'cmaps/'), cMapPacked: true }), /基于深度学习的图像识别方法研究/);
  // both pdf.js entry points pass the maps
  const { lib, log } = fakeLib({ pages: 1 });
  await H.create(async () => lib, (input) => input).extractHints({ name: 'x.pdf', arrayBuffer: async () => new ArrayBuffer(4) });
  assert.equal(log.data.cMapUrl, '/vendor/pdfjs/cmaps/');
  assert.equal(log.data.cMapPacked, true);
  assert.ok(fs.readFileSync(path.join(__dirname, '../app/static/index.html'), 'utf8')
    .includes("cMapUrl: '/vendor/pdfjs/cmaps/', cMapPacked: true"));
});

test('a read that takes too long is abandoned with a plain message', async () => {
  await assert.rejects(H.withTimeout(new Promise(() => {}), 20), /读取超时/);
  assert.equal(await H.withTimeout(Promise.resolve(7), 1000), 7);
});
