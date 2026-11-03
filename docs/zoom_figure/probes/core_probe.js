// Read-only probe: runs the real zoomCore() from ZoomFigure.html under Node.
// Reads the HTML and a few TIFFs, writes only into the scratch folder given as argv[2].
const fs = require('fs');
const path = require('path');
const OUT = process.argv[2];
const HTML = 'E:/11_2_26 Date/Zoom_Figure_Tool/ZoomFigure.html';
const DATA = 'E:/11_2_26 Date/';
const html = fs.readFileSync(HTML, 'utf8');
const a = html.indexOf('function zoomCore(){');
const b = html.indexOf('</script>', a);
const Core = new Function(html.slice(a, b) + '\nreturn zoomCore();')();

function fileOf(p) {
  return fs.openAsBlob(p).then(bl => ({
    name: path.basename(p), size: bl.size,
    slice: (s, e) => bl.slice(s, e),
  }));
}
function engine() {
  const pend = new Map(); let id = 1;
  const eng = Core.createEngine(m => {
    const r = pend.get(m.reqId); if (!r) return;
    if (m.type === 'done') { pend.delete(m.reqId); r.res(m.result); }
    else if (m.type === 'error') { pend.delete(m.reqId); r.rej(new Error(m.message)); }
  });
  return (cmd, args) => new Promise((res, rej) => {
    const reqId = id++; pend.set(reqId, { res, rej });
    eng.handle(Object.assign({ reqId, cmd }, args));
  });
}
// seeded PRNG so the differential cases can be regenerated
let seed = 123456789;
function rnd() { seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5; seed >>>= 0; return seed / 4294967296; }
const ri = (lo, hi) => lo + Math.floor(rnd() * (hi - lo + 1));

function defaultStyle() {
  return { frameColors: ['#000000', '#ff0000', '#ffff00', '#ffff00', '#ffff00', '#ffff00'], frameT: 0.8, boxT: 0.7, gap: 0.7, margin: 1, bg: '#ffffff', rowAlign: 'right',
    label: { size: 7, inset: 5, corner: 'tl', color: '#ffffff', bold: true },
    scale: { mode: 'auto', lengthUm: null, panels: 'last', color: '#ffffff', thick: 1.4, textSize: 9, margin: 5, gap: 3 } };
}

(async () => {
  const out = {};
  const call = engine();

  // ---------- real file headers and scans
  const files = ['P5_10_27_26_A2_lyophilized.tif', 'P5_10_27_26_C2_lyophilized.tif', 'P5_10_27_26_B1_Actin_Positive_Control.tif', 'P5_10_27_26_B2_P21_PC_DIC.tif', 'P5_10_27_26_B1_Actin_PC_Hoechst.tif'];
  out.files = {};
  let sid = 1;
  for (const f of files) {
    const file = await fileOf(DATA + f);
    const t0 = Date.now();
    const srcId = sid++;
    const res = await call('open', { srcId, file });
    const ms = Date.now() - t0;
    const nch = res.hist.length;
    const bright = Core.isBrightBackground(res.hist, res.range);
    const auto = Core.autoContrastFromHists(res.hist, res.range, 0.1, 99.9);
    const full = Core.fullRangeFromHists(res.hist, res.range);
    const zero = res.hist.map(h => Core.histIgnoreZero(h));
    const zeroCount = res.hist.map(h => h[0]);
    out.files[f] = { meta: res.meta, f: res.f, ovW: res.ovW, ovH: res.ovH, range: res.range, openMs: ms, channels: nch, bright, auto, full, ignoreZero: zero, zeroCount,
      label: Core.detectWellLabel(f) };
    if (f === files[0]) {
      // ---------- golden pixels for the differential check against numpy
      const auto1 = { min: full.min, max: full.max, gamma: 1, invert: false };
      const cases = [
        { name: 'box_a2_panel2', x: 2184, y: 3752, w: 3600, h: 3600, outW: 1200, outH: 1200, mode: 'bilinear' },
        { name: 'box_a2_fraction', x: 1001, y: 2003, w: 5111, h: 5111, outW: 613, outH: 613, mode: 'bilinear' },
        { name: 'up_a2_panel4', x: 4008, y: 5744, w: 612, h: 612, outW: 1200, outH: 1200, mode: 'bilinear' },
        { name: 'near_a2_panel4', x: 4008, y: 5744, w: 612, h: 612, outW: 1200, outH: 1200, mode: 'nearest' },
        { name: 'mixed_axes', x: 4000, y: 5000, w: 900, h: 300, outW: 450, outH: 450, mode: 'bilinear' },
      ];
      out.pixelCases = [];
      for (const c of cases) {
        const buf = await call('resample', Object.assign({ srcId }, c));
        fs.writeFileSync(path.join(OUT, c.name + '.f32'), Buffer.from(buf.buffer));
        const rgba = new Uint8ClampedArray(c.outW * c.outH * 4);
        Core.mapContrast(buf, 1, { min: [12345], max: [54321], gamma: 1.7, invert: true }, rgba);
        const g = new Uint8Array(c.outW * c.outH);
        for (let i = 0; i < g.length; i++) g[i] = rgba[i * 4];
        fs.writeFileSync(path.join(OUT, c.name + '.gamma.u8'), Buffer.from(g));
        const rgba2 = new Uint8ClampedArray(c.outW * c.outH * 4);
        Core.mapContrast(buf, 1, auto1, rgba2);
        const g2 = new Uint8Array(c.outW * c.outH);
        for (let i = 0; i < g2.length; i++) g2[i] = rgba2[i * 4];
        fs.writeFileSync(path.join(OUT, c.name + '.full.u8'), Buffer.from(g2));
        out.pixelCases.push(c);
      }
      out.pixelContrast = { gamma: { min: [12345], max: [54321], gamma: 1.7, invert: true }, full: auto1 };
    }
    const closed = await call('close', { srcId });
    file.slice = null;
  }

  // ---------- A2 worked examples
  const W = 11576, H = 11275;
  const chain = Core.seedChain(W, H, 4, 1, 'whole');
  out.a2Seed = chain;
  const st = { nPanels: 4, zoomAspect: 1, panel1Mode: 'whole', style: defaultStyle(), pixelLinked: true, pixelSize: 0.5895,
    rows: [{ id: 1, label: 'A2', width: W, height: H, chain, pixelSize: null }] };
  out.layout1200 = Core.computeLayout(st, 1200);
  out.ops1200 = Core.figureOps(st, out.layout1200);
  out.layout437 = Core.computeLayout(st, 437);
  out.ops437 = Core.figureOps(st, out.layout437);

  // ---------- nice bar lengths and labels
  out.nice = [0.1, 0.24, 1, 1.4, 2.9, 3.1, 7, 7.1, 10, 25, 31.6, 45, 90.2, 100, 225, 1000, 1414, 3162, 5000, 12000].map(t => [t, Core.niceBarLength(t)]);
  out.fmt = [0.5, 1, 10, 50, 100, 500, 999, 1000, 1500, 2000, 5000, 123.4, 0.123456789, 1e-7].map(v => [v, Core.formatLength(v)]);

  // ---------- labels
  out.labels = {};
  for (const n of ['20x_XY01_Overlay_fullres.tif', 'P5_10_27_26_B1_Actin_PC_Hoechst.tif', 'P5_10_27_26_B2_P21_PC_DIC.tif', 'P21_only.tif', 'well_a3_stain.png', 'A01_x.tif', 'a03_B2.tif', 'O24.tif', 'O25.tif', 'A00.tif', 'B025.tif', 'G2_arrest.tif', 'H12(1).tif', 'XY01.tif', 'C2.lyoph.tif', 'B12_vitamin.tif', 'd2.TIF', 'A1A2.tif']) out.labels[n] = Core.detectWellLabel(n);

  // ---------- histogram rules on hand-made data
  const hist = (bins, m) => { const h = new Uint32Array(bins); for (const [k, v] of Object.entries(m)) h[+k] = v; return h; };
  const R = [0, 65535];
  out.histRules = {
    constant1000: Core.autoContrastFromHists([hist(65536, { 1000: 4096 })], R, 0.1, 99.9),
    constantFull: Core.fullRangeFromHists([hist(65536, { 1000: 4096 })], R),
    allZero: Core.autoContrastFromHists([hist(65536, { 0: 4096 })], R, 0.1, 99.9),
    zeroSpikeIgnored: Core.histIgnoreZero(hist(65536, { 0: 21000, 1: 0, 2: 1000, 3: 0, 500: 90000000 })),
    zeroSpikeNearbyKept: Core.histIgnoreZero(hist(65536, { 0: 19000, 2: 1000, 500: 90000000 })),
    zeroSpikeTooFew: Core.histIgnoreZero(hist(65536, { 0: 1000, 500: 90000000 })),
    brightAtBoundary60: Core.isBrightBackground([hist(65536, { 600: 100, 1000: 1 })], R),
    brightBelowBoundary: Core.isBrightBackground([hist(65536, { 599: 100, 1000: 1 })], R),
    brightMostlyZero: Core.isBrightBackground([hist(65536, { 0: 200, 600: 100, 1000: 1 })], R),
    brightRgbNever: Core.isBrightBackground([hist(65536, { 600: 100, 1000: 1 }), hist(65536, { 600: 100, 1000: 1 }), hist(65536, { 600: 100, 1000: 1 })], R),
  };

  // ---------- what a merged overlay would do if it could be opened: per-channel independent stretch
  const gauss = (mu, sd, n) => { const h = new Uint32Array(65536); for (let i = 0; i < n; i++) { const u = Math.sqrt(-2 * Math.log(rnd() + 1e-12)) * Math.cos(6.283185 * rnd()); const v = Math.min(65535, Math.max(0, Math.round(mu + sd * u))); h[v]++; } return h; };
  const rg = gauss(40000, 3000, 200000);
  const bb = gauss(40000, 3000, 200000);
  const stain = gauss(62000, 2000, 2000); for (let i = 0; i < 65536; i++) bb[i] += stain[i];
  const ov = [rg, rg, bb];
  const ovAuto = Core.autoContrastFromHists(ov, R, 0.1, 99.9), ovFull = Core.fullRangeFromHists(ov, R);
  const px = new Float32Array([40000, 40000, 40000]);
  const m1 = new Uint8ClampedArray(4); Core.mapContrast(px, 3, { min: ovAuto.min, max: ovAuto.max, gamma: 1 }, m1);
  const m2 = new Uint8ClampedArray(4); Core.mapContrast(px, 3, { min: ovFull.min, max: ovFull.max, gamma: 1 }, m2);
  out.simulatedOverlay = { note: 'R==G gray at 40000 +/- 3000, B the same plus 1% stain at 62000. Neutral gray pixel (40000,40000,40000).', isBright: Core.isBrightBackground(ov, R), auto: ovAuto, full: ovFull, grayMappedAuto: Array.from(m1), grayMappedFull: Array.from(m2) };

  // ---------- refusals on hand-built headers
  function tiffBytes(tags, nextIfd = 0) {
    const n = tags.length, b = Buffer.alloc(8 + 2 + n * 12 + 4 + 64);
    b.write('II', 0); b.writeUInt16LE(42, 2); b.writeUInt32LE(8, 4); b.writeUInt16LE(n, 8);
    tags.forEach(([t, ty, c, v], i) => { const o = 10 + i * 12; b.writeUInt16LE(t, o); b.writeUInt16LE(ty, o + 2); b.writeUInt32LE(c, o + 4); if (ty === 3) b.writeUInt16LE(v, o + 8); else b.writeUInt32LE(v, o + 8); });
    b.writeUInt32LE(nextIfd, 10 + n * 12);
    return b;
  }
  const base = (over) => { const m = new Map([[256, [256, 3, 1, 64]], [257, [257, 3, 1, 64]], [258, [258, 3, 1, 16]], [259, [259, 3, 1, 1]], [262, [262, 3, 1, 1]], [273, [273, 4, 1, 40]], [277, [277, 3, 1, 1]], [278, [278, 3, 1, 64]], [279, [279, 4, 1, 8192]]]); for (const [t, ty, c, v] of over) m.set(t, [t, ty, c, v]); return [...m.values()].sort((x, y) => x[0] - y[0]); };
  const refusals = {
    'deflate 8': base([[259, 3, 1, 8]]), 'deflate 32946': base([[259, 3, 1, 32946]]), 'lzw 5': base([[259, 3, 1, 5]]), 'jpeg 7': base([[259, 3, 1, 7]]), 'packbits': base([[259, 3, 1, 32773]]), 'unknown compression 9999': base([[259, 3, 1, 9999]]),
    'palette': base([[262, 3, 1, 3]]), 'cmyk': base([[262, 3, 1, 5]]), 'planar': base([[277, 3, 1, 3], [262, 3, 1, 2], [284, 3, 1, 2]]), 'spp5': base([[277, 3, 1, 5]]), 'signed16': base([[339, 3, 1, 2]]), 'float64': base([[258, 3, 1, 64], [339, 3, 1, 3]]), 'uint32': base([[258, 3, 1, 32]]), '1bit': base([[258, 3, 1, 1]]), 'no size': base([[256, 3, 1, 0]]),
  };
  out.refusals = {};
  for (const [k, tags] of Object.entries(refusals)) {
    const bytes = tiffBytes(tags);
    const size = 64 * 64 * 2 + 40;
    const read = async (o, l) => { const c = Buffer.alloc(l); bytes.copy(c, 0, o, o + l); return c.buffer.slice(c.byteOffset, c.byteOffset + l); };
    try { const m = await Core.parseTiffHeader(read, size, k.replace(/ /g, '_') + '.tif'); out.refusals[k] = 'ACCEPTED ' + JSON.stringify({ dtype: m.dtype, channels: m.channels, spp: m.spp }); }
    catch (e) { out.refusals[k] = e.message; }
  }
  // a 2-sample and a 4-sample file: what is actually read
  for (const spp of [2, 4]) {
    const bytes = tiffBytes(base([[277, 3, 1, spp]]));
    const read = async (o, l) => { const c = Buffer.alloc(l); bytes.copy(c, 0, o, o + l); return c.buffer.slice(c.byteOffset, c.byteOffset + l); };
    const m = await Core.parseTiffHeader(read, 1e7, 'x.tif');
    out['spp' + spp] = { channels: m.channels, spp: m.spp, bytesPerPixel: m.bytesPerPixel };
  }

  // ---------- Uint8ClampedArray rounding, the export's final step
  const cl = new Uint8ClampedArray(6); [0.5, 1.5, 2.5, 3.5, 254.5, -3].forEach((v, i) => { cl[i] = v; }); out.clampedRounding = Array.from(cl);
  out.mathRound = [0.5, 1.5, 2.5, -0.5, -1.5, 10.5].map(v => [v, Math.round(v)]);

  // ---------- differential cases for the geometry port
  const diff = { fit: [], seed: [], anchor: [], resize: [], draw: [], move: [], aspect: [], pct: [], layout: [] };
  const aspects = [1, 4 / 3, 1.5, 16 / 9, 0.75, 2 / 3, 0.2, 5, 1.2345];
  for (let n = 0; n < 4000; n++) {
    const asp = aspects[ri(0, aspects.length - 1)];
    const wnt = rnd() * 3000, mw = ri(1, 3000), mh = ri(1, 3000);
    diff.fit.push([wnt, asp, mw, mh, Core.fitSize(wnt, asp, mw, mh)]);
  }
  for (let n = 0; n < 2000; n++) {
    const W = ri(16, 20000), H = ri(16, 20000), np = ri(2, 6), asp = aspects[ri(0, aspects.length - 1)];
    const mode = ['whole', 'square'][ri(0, 1)];
    const ch = Core.seedChain(W, H, np, asp, mode);
    diff.seed.push([W, H, np, asp, mode, Core.cloneChain(ch)]);
    const i = ri(1, np - 1), p = ch[i - 1];
    const ax = ri(p.x, p.x + p.w), ay = ri(p.y, p.y + p.h), px = ax + (rnd() - 0.5) * p.w, py = ay + (rnd() - 0.5) * p.h;
    const box = Core.boxFromAnchor(ax, ay, px, py, p, asp);
    diff.anchor.push([ax, ay, px, py, { ...p }, asp, box]);
    diff.resize.push([Core.cloneChain(ch), i, box, asp, W, H, Core.resizeChain(ch, i, box, asp, W, H)]);
    diff.draw.push([Core.cloneChain(ch), i, box, asp, W, H, Core.drawChain(ch, i, box, asp, W, H)]);
    const dx = (rnd() - 0.5) * W, dy = (rnd() - 0.5) * H, j = ri(0, np - 1);
    diff.move.push([Core.cloneChain(ch), j, dx, dy, W, H, Core.moveChain(ch, j, dx, dy, W, H)]);
    const asp2 = aspects[ri(0, aspects.length - 1)];
    diff.aspect.push([Core.cloneChain(ch), asp2, Core.changeAspect(Core.cloneChain(ch), asp2)]);
    // full layout and drawing list
    const stL = { nPanels: np, zoomAspect: asp, style: defaultStyle(), pixelLinked: true, pixelSize: 0.05 + rnd() * 2,
      rows: [{ id: 1, label: 'A2', width: W, height: H, chain: Core.cloneChain(ch), pixelSize: null }] };
    if (ri(0, 1)) stL.style.rowAlign = 'left';
    stL.style.label.corner = ['tl', 'tr', 'bl', 'br'][ri(0, 3)];
    if (ri(0, 2) === 0) { stL.style.scale.panels = [ri(0, np - 1)]; }
    const panelH = ri(16, 8000);
    const L = Core.computeLayout(stL, panelH);
    diff.layout.push([stL, panelH, L, Core.figureOps(stL, L)]);
  }
  fs.writeFileSync(path.join(OUT, 'diff_cases.json'), JSON.stringify(diff));
  // ---------- pctPx is private, so derive it from layouts: gap at every H
  const stP = { nPanels: 2, zoomAspect: 1, style: defaultStyle(), rows: [{ chain: [{ x: 0, y: 0, w: 100, h: 100 }, { x: 0, y: 0, w: 50, h: 50 }] }] };
  const pct = []; for (let H = 16; H <= 8000; H++) { const L = Core.computeLayout(stP, H); pct.push([H, L.gap, L.margin, L.frame, L.box, L.rows[0].panels[0].w]); }
  fs.writeFileSync(path.join(OUT, 'pct_table.json'), JSON.stringify(pct));

  fs.writeFileSync(path.join(OUT, 'probe_out.json'), JSON.stringify(out, null, 1));
  console.log(JSON.stringify(out, (k, v) => (k === 'ops1200' || k === 'ops437' ? undefined : v), 1));
  process.exit(0);
})().catch(e => { console.error('FAILED', e); process.exit(1); });
