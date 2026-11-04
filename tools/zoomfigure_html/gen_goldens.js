// Goldens for the Zoom Figure geometry port: what the real tool does, run under Node.
//
//   node tools/zoomfigure_html/gen_goldens.js
//
// Reads ZoomFigure.html beside this file and writes src/raman/session/testdata/zoom_goldens.json.gz. Run it
// by hand, and only when the tool changes: the tests need neither Node nor the HTML. The cases are seeded and
// the file carries no date, so a second run gives the same bytes.
//
// Every expected value comes from the tool's own functions, cut out of its source and not copied. Two of the
// functions the port needs are private to zoomCore (parentBounds, pctPx), so they are added to its return
// list in memory. hitPanel and hitBox live in the app's script, not in zoomCore, so they are built from their
// source text with the three globals they read (ui, S, dpr) passed in.
const fs = require('fs');
const path = require('path');
const zlib = require('zlib');
const crypto = require('crypto');

const HTML = path.join(__dirname, 'ZoomFigure.html');
const OUT = path.join(__dirname, '..', '..', 'src', 'raman', 'session', 'testdata', 'zoom_goldens.json.gz');
const CASES = 200;
// Layouts and drawing lists were half the file at 200 each (306 KB gzipped), so they are thinned to stay near
// 200 KB. The checks at the end of this script hold them to reaching every kind of op.
const LAYOUT_CASES = 60;

const html = fs.readFileSync(HTML, 'utf8');

function between(text, start, end) {
  const a = text.indexOf(start), b = text.indexOf(end, a);
  if (a < 0 || b < 0) throw new Error('Not found in the tool: ' + start);
  return text.slice(a, b);
}

const EXPORTS = 'return {UserError,';
const coreSource = between(html, 'function zoomCore(){', '</script>');
if (coreSource.split(EXPORTS).length !== 2) throw new Error('The return list of zoomCore moved.');
const Core = new Function(coreSource.replace(EXPORTS, 'return {parentBounds,pctPx,UserError,') + '\nreturn zoomCore();')();
const hitSource = between(html, 'function hitPanel(pos){', 'function toNative(') + between(html, 'function hitBox(h,pos){', 'function setCursor(');
const makeHit = new Function('ui', 'S', 'dpr', hitSource + '\nreturn {hitPanel,hitBox};');
const toNative = new Function(between(html, 'function toNative(p,pos){', 'function hitBox(h,pos){') + '\nreturn toNative;')();

// xorshift32, as in docs/zoom_figure/probes/core_probe.js. Each function has its own stream, so adding cases
// to one leaves the others as they were.
function stream(name) {
  let seed = 123456789;
  for (const ch of name) seed = (Math.imul(seed, 31) + ch.charCodeAt(0)) >>> 0;
  seed = seed || 1;
  const rnd = () => { seed ^= seed << 13; seed ^= seed >>> 17; seed ^= seed << 5; seed >>>= 0; return seed / 4294967296; };
  const ri = (lo, hi) => lo + Math.floor(rnd() * (hi - lo + 1));
  return { rnd, ri, pick: a => a[ri(0, a.length - 1)], chance: p => rnd() < p };
}

const clone = v => JSON.parse(JSON.stringify(v));
const ASPECTS = [1, 4 / 3, 1.5, 16 / 9, 0.75, 2 / 3, 0.2, 5, 1.2345];
const COLORS = ['#000000', '#ffffff', '#ff0000', '#ffff00', '#00ff00', '#00ffff'];

function defaultStyle() {
  return { frameColors: ['#000000', '#ff0000', '#ffff00', '#ffff00', '#ffff00', '#ffff00'], frameT: 0.8, boxT: 0.7, gap: 0.7, margin: 1, bg: '#ffffff', rowAlign: 'right',
    label: { size: 7, inset: 5, corner: 'tl', color: '#ffffff', bold: true },
    scale: { mode: 'auto', lengthUm: null, panels: 'last', color: '#ffffff', thick: 1.4, textSize: 9, margin: 5, gap: 3 } };
}

// The tool's style with its limits walked: frame 0 means no frame, box 0 still draws 1 px, and so on.
function randomStyle(g, n) {
  const s = defaultStyle();
  if (g.chance(0.3)) return s;
  s.frameT = g.pick([0, 0.8, 2.5, g.rnd() * 20]);
  s.boxT = g.pick([0, 0.05, 0.7, g.rnd() * 20]);
  s.gap = g.pick([0, 0.7, g.rnd() * 30]);
  s.margin = g.pick([0, 1, g.rnd() * 30]);
  s.rowAlign = g.pick(['right', 'left']);
  s.label.size = g.pick([0.5, 7, g.rnd() * 50]);
  s.label.inset = g.pick([0, 5, g.rnd() * 60]);
  s.label.corner = g.pick(['tl', 'tr', 'bl', 'br']);
  s.label.bold = g.chance(0.5);
  s.label.color = g.pick(COLORS);
  s.scale.color = g.pick(COLORS);
  s.scale.thick = g.pick([0.05, 1.4, g.rnd() * 20]);
  s.scale.textSize = g.pick([0.5, 9, g.rnd() * 40]);
  s.scale.margin = g.pick([0, 5, g.rnd() * 30]);
  s.scale.gap = g.pick([0, 3, g.rnd() * 30]);
  if (g.chance(0.4)) { s.scale.mode = 'manual'; s.scale.lengthUm = g.pick([null, 0, 50, 1000, 1500, g.rnd() * 2000]); }
  if (g.chance(0.4)) s.scale.panels = g.pick([[], [0], [g.ri(0, n - 1)], [0, n - 1]]);
  return s;
}

// A seed chain, then the gestures a hand would make on it, so the chains are not all the seed's tidy thirds.
function randomChain(g, W, H, n, aspect, mode) {
  let ch = Core.seedChain(W, H, n, aspect, mode);
  for (let k = g.ri(0, 2); k > 0 && n > 1; k--) {
    const i = g.ri(1, n - 1), p = ch[i - 1];
    const ax = g.ri(p.x, p.x + p.w), ay = g.ri(p.y, p.y + p.h);
    const box = Core.boxFromAnchor(ax, ay, ax + (g.rnd() - 0.5) * p.w, ay + (g.rnd() - 0.5) * p.h, p, aspect);
    const gesture = g.ri(0, 3);
    if (gesture === 0) ch = Core.resizeChain(ch, i, box, aspect, W, H);
    else if (gesture === 1) ch = Core.drawChain(ch, i, box, aspect, W, H);
    else if (gesture === 2) ch = Core.moveChain(ch, i, (g.rnd() - 0.5) * W, (g.rnd() - 0.5) * H, W, H);
    else ch = Core.resizeChain(ch, i, { ...p }, aspect, W, H);  // A box filling its parent, as hitBox's 0.9 rule needs.
  }
  return ch;
}

function randomState(g, opts) {
  const o = Object.assign({ rows: [1, 1, 2, 3], side: 20000, maxPanels: 6 }, opts);
  const n = g.ri(2, o.maxPanels), aspect = g.pick(ASPECTS), mode = g.pick(['whole', 'square']);
  const rows = [];
  for (let r = g.pick(o.rows); r > 0; r--) {
    const W = g.ri(16, o.side), H = g.ri(16, o.side);
    rows.push({ id: rows.length + 1, label: g.pick(['A2', 'B12', '', 'Hoechst']), width: W, height: H, chain: randomChain(g, W, H, n, aspect, mode), pixelSize: g.pick([null, 0, 0.05 + g.rnd() * 2]) });
  }
  return { nPanels: n, zoomAspect: aspect, style: randomStyle(g, n), pixelLinked: g.chance(0.7), pixelSize: g.pick([null, 0.05 + g.rnd() * 2, 0.05 + g.rnd() * 2]), rows };
}

const randomPanelH = g => g.pick([g.ri(16, 8000), 16 + g.rnd() * 7984, g.ri(16, 1500)]);

function randomBox(g, side) {
  return { x: g.ri(-side, side), y: g.ri(-side, side), w: g.ri(1, side), h: g.ri(1, side) };
}

function seeded(name, count, make) {
  const g = stream(name), out = [];
  for (let n = 0; n < count; n++) out.push(make(g, n));
  return out;
}

const G = { meta: { source: 'tools/zoomfigure_html/ZoomFigure.html', source_sha256_lf: crypto.createHash('sha256').update(html.replace(/\r\n/g, '\n')).digest('hex'), generator: 'tools/zoomfigure_html/gen_goldens.js', node: process.version } };

// Written as the first cases: ties, the one value where floor(x + 0.5) is not Math.round, and a float past 2^52.
const ROUND_EDGES = [0.5, 1.5, 2.5, -0.5, -1.5, -2.5, 0.49999999999999994, -0.49999999999999994, 4503599627370497, 1e-20, -1e-20];
G.js_round = seeded('js_round', CASES, (g, n) => {
  const x = n < ROUND_EDGES.length ? ROUND_EDGES[n] : g.ri(-3000, 3000) + g.pick([0, 0.5, 0.25, 0.75, g.rnd()]);
  return { in: [x], out: Math.round(x) };
});
// Half the cases have a > b: the tool's clamp is not np.clip there.
G.clamp = seeded('clamp', CASES, g => {
  const a = g.ri(-500, 500), b = g.chance(0.5) ? a - g.ri(1, 300) : a + g.ri(0, 300), v = g.pick([g.ri(-800, 800), a, b, g.ri(-800, 800) + 0.5]);
  return { in: [v, a, b], out: Core.clamp(v, a, b) };
});
G.fit_size = seeded('fit_size', CASES, g => {
  const big = g.chance(0.8), args = [g.pick([0, g.rnd() * 3000, g.ri(0, 3000) + 0.5]), g.pick(ASPECTS), big ? g.ri(1, 3000) : g.ri(1, 24), big ? g.ri(1, 3000) : g.ri(1, 24)];
  if (g.chance(0.2)) args.push(g.pick([1, 16, 32]));
  return { in: args, out: Core.fitSize(...args) };
});
G.center_in_parent = seeded('center_in_parent', CASES, g => {
  const b = randomBox(g, 3000), p = randomBox(g, 3000);
  return { in: [clone(b), clone(p)], out: Core.clampIntoParent(b, p) };
});
G.panel1_crop = seeded('panel1_crop', CASES, g => {
  const W = g.ri(1, 20000), H = g.ri(1, 20000), mode = g.pick(['whole', 'square', 'custom']), cur = g.chance(0.8) ? randomBox(g, 20000) : null;
  return { in: [W, H, mode, cur], out: Core.panel1Crop(W, H, mode, cur) };
});
G.seed_child = seeded('seed_child', CASES, g => {
  const p = { x: g.ri(0, 9000), y: g.ri(0, 9000), w: g.ri(1, 12000), h: g.ri(1, 12000) }, a = g.pick(ASPECTS);
  return { in: [p, a], out: Core.seedChild(p, a) };
});
G.seed_chain = seeded('seed_chain', CASES, g => {
  const args = [g.ri(1, 20000), g.ri(1, 20000), g.ri(1, 6), g.pick(ASPECTS), g.pick(['whole', 'square'])];
  return { in: args, out: Core.seedChain(...args) };
});
G.refit_descendants = seeded('refit_descendants', CASES, g => {
  const W = g.ri(16, 20000), H = g.ri(16, 20000), n = g.ri(2, 6), a = g.pick(ASPECTS), ch = randomChain(g, W, H, n, a, 'whole');
  // The box above them shrinks or moves, so that some children no longer fit and some are only out of place.
  const i = g.ri(0, n - 2), b = ch[i];
  b.w = g.ri(1, b.w); b.h = g.ri(1, b.h); b.x += g.ri(0, W - b.w - b.x > 0 ? W - b.w - b.x : 0);
  return { in: [clone(ch), i, a], out: Core.refitDescendants(Core.cloneChain(ch), i, a) };
});
G.parent_bounds = seeded('parent_bounds', CASES, g => {
  const W = g.ri(16, 20000), H = g.ri(16, 20000), n = g.ri(1, 6), ch = Core.seedChain(W, H, n, g.pick(ASPECTS), 'whole'), i = g.ri(0, n - 1);
  return { in: [ch, i, W, H], out: Core.parentBounds(ch, i, W, H) };
});
G.move_chain = seeded('move_chain', CASES, g => {
  const W = g.ri(16, 20000), H = g.ri(16, 20000), n = g.ri(2, 6), ch = randomChain(g, W, H, n, g.pick(ASPECTS), 'whole');
  const args = [ch, g.ri(0, n - 1), (g.rnd() - 0.5) * W, (g.rnd() - 0.5) * H, W, H];
  return { in: clone(args), out: Core.moveChain(...args) };
});
// One in ten is a straight drag, level with the anchor one way or the other: a box then grows right and down, which
// a random float never lands on. The draws still happen, so the other cases stay as they were.
G.box_from_anchor = seeded('box_from_anchor', CASES, (g, n) => {
  const p = { x: g.ri(0, 9000), y: g.ri(0, 9000), w: g.ri(1, 12000), h: g.ri(1, 12000) }, ax = g.ri(p.x, p.x + p.w), ay = g.ri(p.y, p.y + p.h);
  const px = ax + (g.rnd() - 0.5) * p.w, py = ay + (g.rnd() - 0.5) * p.h;
  const args = [ax, ay, n % 10 === 0 ? ax : px, n % 10 === 1 ? ay : py, p, g.pick(ASPECTS)];
  return { in: clone(args), out: Core.boxFromAnchor(...args) };
});
// A random new box for link i: inside its parent as a drag makes it, or fractional as a typed field can.
function randomEdit(g, ch, i, a, W, H) {
  const p = ch[i - 1] || { x: 0, y: 0, w: W, h: H };
  const ax = g.ri(p.x, p.x + p.w), ay = g.ri(p.y, p.y + p.h);
  const box = Core.boxFromAnchor(ax, ay, ax + (g.rnd() - 0.5) * p.w, ay + (g.rnd() - 0.5) * p.h, p, a);
  return g.chance(0.3) ? { x: box.x + g.rnd(), y: box.y + g.rnd(), w: box.w + g.rnd(), h: box.h + g.rnd() } : box;
}
G.resize_chain = seeded('resize_chain', CASES, g => {
  const W = g.ri(16, 20000), H = g.ri(16, 20000), n = g.ri(2, 6), a = g.pick(ASPECTS), ch = randomChain(g, W, H, n, a, 'whole'), i = g.ri(0, n - 1);
  const args = [ch, i, randomEdit(g, ch, i, a, W, H), a, W, H];
  return { in: clone(args), out: Core.resizeChain(...args) };
});
G.draw_chain = seeded('draw_chain', CASES, g => {
  const W = g.ri(16, 20000), H = g.ri(16, 20000), n = g.ri(2, 6), a = g.pick(ASPECTS), ch = randomChain(g, W, H, n, a, 'whole'), i = g.ri(1, n - 1);
  const args = [ch, i, randomEdit(g, ch, i, a, W, H), a, W, H];
  return { in: clone(args), out: Core.drawChain(...args) };
});
G.change_aspect = seeded('change_aspect', CASES, g => {
  const W = g.ri(16, 20000), H = g.ri(16, 20000), n = g.ri(2, 6), ch = randomChain(g, W, H, n, g.pick(ASPECTS), 'whole'), a = g.pick(ASPECTS);
  return { in: [clone(ch), a], out: Core.changeAspect(ch, a) };
});
G.pct_px = seeded('pct_px', CASES, g => {
  const args = [g.ri(1, 8000), g.pick([0, -1, null, 0.05, 0.7, 0.8, 1, 1.4, 3, 5, 7, 9, g.rnd() * 30]), g.chance(0.5)];
  return { in: args, out: Core.pctPx(...args) };
});
// The contract's worked example: A2 at its two heights, section 8 and 9, then seeded figures.
const A2 = (() => {
  const W = 11576, H = 11275;
  return { nPanels: 4, zoomAspect: 1, panel1Mode: 'whole', style: defaultStyle(), pixelLinked: true, pixelSize: 0.5895,
    rows: [{ id: 1, label: 'A2', width: W, height: H, chain: Core.seedChain(W, H, 4, 1, 'whole'), pixelSize: null }] };
})();
const withScale = scale => { const st = clone(A2); Object.assign(st.style.scale, scale); return st; };
const NEAR_SQUARE = Object.assign(clone(A2), { rows: [{ ...A2.rows[0], width: 2048, height: 2044, chain: Core.seedChain(2048, 2044, 4, 1, 'whole') }] });
function layoutCases(name, run) {
  // After the worked example, four rules the seeded figures never land on, each held by a check at the end: Auto with
  // a length left over (the tool's scaleMode handler never clears it), a panel 1 just inside the aspect tolerance that
  // must still follow its image, a bar under half a pixel that still draws 1 px, and a bar exactly as wide as fits.
  const edge = [[A2, 1200], [A2, 437], [Object.assign(clone(A2), { rows: [] }), 300],
    [withScale({ mode: 'auto', lengthUm: 200 }), 1200], [NEAR_SQUARE, 1200],
    [withScale({ mode: 'manual', lengthUm: 1, panels: [0] }), 437],
    [withScale({ mode: 'manual', lengthUm: 1080 * 0.5895 * 418 / 1200 }), 1200]];
  const made = seeded(name, LAYOUT_CASES, (g, n) => (n < edge.length ? edge[n] : [randomState(g), randomPanelH(g)]));
  return made.map(args => ({ in: clone(args), out: clone(run(...args)) }));
}
G.compute_layout = layoutCases('compute_layout', (st, H) => Core.computeLayout(st, H));
G.figure_ops = layoutCases('figure_ops', (st, H) => Core.figureOps(st, Core.computeLayout(st, H)));
const NICE_EDGES = [0, -5, 0.1, 0.24, 1, 1.4, 2.9, 3.1, 7, 7.1, 10, 25, 31.6, 45, 90.2, 100, 225, 1000, 1414, 3162, 5000, 12000];
G.nice_bar_length = seeded('nice_bar_length', CASES, (g, n) => {
  const t = n < NICE_EDGES.length ? NICE_EDGES[n] : Math.pow(10, g.rnd() * 12 - 6);
  return { in: [t], out: Core.niceBarLength(t) };
});
// 100000.5 is an exact tie at 6 digits, where toPrecision goes up and Python's format goes to even.
const LENGTH_EDGES = [0, 0.5, 1, 10, 50, 100, 500, 999, 1000, 1500, 2000, 5000, 123.4, 0.123456789, 1e-7, 1.5e-7, 0.00005, 0.000001, 100000.5, 100001.5, 1234567.5, 1e21, 1e24, 1000000];
G.format_length = seeded('format_length', CASES, (g, n) => {
  const L = n < LENGTH_EDGES.length ? LENGTH_EDGES[n] : g.pick([g.ri(1, 9000) * 1000, g.ri(1, 99999), Math.pow(10, g.rnd() * 30 - 9), g.ri(1, 999999) + 0.5]);
  return { in: [L], out: Core.formatLength(L) };
});

// Pointer positions aimed where the rules change: each corner's tolerance, boxes under 12 px, boxes around 0.9 of
// their panel, the last panel, the half-open panel edges, and off every panel. The tolerance's lower limit of 3 px
// cannot be aimed at: hitBox only reaches it for a box of at least 12 px, and a third of that is already 4.
const DPRS = [1, 1.25, 1.5, 2];
const hitRules = { 'tiny box grabbed from just outside': 0, 'box nearly filling its panel': 0, 'box just under the 0.9 line': 0 };
G.hit_test = seeded('hit_test', CASES, g => {
  const st = randomState(g, { rows: [1, 2], maxPanels: 4 });
  const { gap, margin, rowAlign } = st.style;
  st.style = Object.assign(defaultStyle(), { gap, margin, rowAlign });  // Nothing else in a style moves a panel.
  const H = g.pick([g.ri(40, 200), g.ri(200, 1200)]), d = g.pick(DPRS);
  const r = g.ri(0, st.rows.length - 1), i = g.ri(0, st.nPanels - 1), chain = st.rows[r].chain, hasBox = i + 1 < st.nPanels;
  const aim = g.pick([0, 1, 1, 1, 2, 3, 4, 5, 6, 6, 7, 7]);
  if (hasBox && aim === 6) {
    const c = chain[i], s = g.pick([0.85, 0.89, 0.9, 0.91, 0.95]), w = Math.max(1, Math.round(c.w * s)), h = Math.max(1, Math.round(c.h * s));
    chain[i + 1] = { x: c.x + Math.floor((c.w - w) / 2), y: c.y + Math.floor((c.h - h) / 2), w, h };
  }
  if (hasBox && aim === 7) {
    const c = chain[i], w = Math.max(1, Math.min(c.w, c.h, Math.round(g.ri(2, 14) * d * c.h / H)));
    chain[i + 1] = { x: c.x + g.ri(0, c.w - w), y: c.y + g.ri(0, c.h - w), w, h: w };
  }
  const L = Core.computeLayout(st, H), p = L.rows[r].panels[i], c = p.crop;
  const b = chain[i + 1] || c, sx = p.w / c.w, sy = p.h / c.h;
  const x0 = p.x + (b.x - c.x) * sx, y0 = p.y + (b.y - c.y) * sy, x1 = x0 + b.w * sx, y1 = y0 + b.h * sy;
  let x, y;
  if (aim === 0) { x = p.x + g.rnd() * p.w; y = p.y + g.rnd() * p.h; }
  else if (aim === 1) { x = g.pick([x0, x1]) + (g.rnd() - 0.5) * 24 * d; y = g.pick([y0, y1]) + (g.rnd() - 0.5) * 24 * d; }
  else if (aim === 2) { x = g.pick([x0, x1]) + g.pick([-1, 1]) * g.pick([3, 8, 10]) * d; y = g.pick([y0, y1]); }
  else if (aim === 3) { x = x0 + g.rnd() * (x1 - x0); y = y0 + g.rnd() * (y1 - y0); }
  else if (aim === 4) { x = g.pick([p.x, p.x + p.w, p.x + p.w - 1]); y = g.pick([p.y, p.y + p.h, p.y + p.h - 1]); }
  else if (aim === 5) { x = g.pick([-3, L.W + 3, p.x + p.w + L.gap / 2]); y = g.pick([-3, L.H + 3, p.y + g.rnd() * p.h]); }
  else if (aim === 6) { x = x0 + (0.3 + 0.4 * g.rnd()) * (x1 - x0); y = y0 + (0.3 + 0.4 * g.rnd()) * (y1 - y0); }
  else { x = g.pick([x0, x1]) + g.pick([-1, 1]) * g.pick([2, 3, 4, 9, 10, 11]) * d; y = g.pick([y0, y1, (y0 + y1) / 2]); }
  const { hitPanel, hitBox } = makeHit({ layout: L }, st, () => d);
  const h = hitPanel({ x, y }), hb = h ? hitBox(h, { x, y }) : { kind: 'none' };
  const onThisBox = x >= x0 && x <= x1 && y >= y0 && y <= y1;
  if (hasBox && h && h.rowIdx === r && h.panel === i) {
    if (hb.kind === 'inside' && !onThisBox) hitRules['tiny box grabbed from just outside']++;
    if (hb.kind === 'empty' && onThisBox) hitRules['box nearly filling its panel']++;
    if (hb.kind === 'inside' && onThisBox && x1 - x0 >= 0.8 * p.w && y1 - y0 >= 0.8 * p.h) hitRules['box just under the 0.9 line']++;
  }
  return { in: [clone(st), H, x, y, d], out: { kind: hb.kind, corner: hb.corner || null, row: h ? h.rowIdx : null, panel: h ? h.panel : null } };
});

// A pointer anywhere on or off a panel: a drag runs past its panel's edge, and the pointer's position has fractions.
G.to_native = seeded('to_native', CASES, g => {
  const st = randomState(g), H = randomPanelH(g), L = Core.computeLayout(st, H);
  const r = g.ri(0, st.rows.length - 1), i = g.ri(0, st.nPanels - 1), p = L.rows[r].panels[i];
  const x = p.x + (g.rnd() * 1.5 - 0.25) * p.w, y = p.y + (g.rnd() * 1.5 - 0.25) * p.h;
  return { in: [{ img: { x: p.x, y: p.y, w: p.w, h: p.h }, box: p.crop }, x, y], out: toNative(p, { x, y }) };
});

// The RGB branches the earlier probe lacked. Nothing in zoom_geometry uses them: they are here for the contrast
// and reader ports, and the tests check them now against the documented formula, per color plane.
G.map_contrast_rgb = seeded('map_contrast_rgb', 6, (g, n) => {
  const buf = new Float32Array(3 * 40);
  for (let i = 0; i < buf.length; i++) buf[i] = g.pick([g.ri(0, 65535), g.ri(0, 65535) + 0.5, g.ri(1000, 1255)]);
  const contrast = { min: [g.ri(0, 2000), 1000, 0], max: [g.ri(30000, 65535), 1255, 65535], gamma: n % 3 === 1 ? 1.7 : 1, invert: n % 3 === 2 };
  const out = new Uint8ClampedArray(4 * 40);
  Core.mapContrast(buf, 3, contrast, out);
  return { in: { buf: Array.from(buf), contrast }, out: Array.from(out) };
});
G.accumulate_box_block_rgb = seeded('accumulate_box_block_rgb', 4, (g, n) => {
  const W = 16, H = 12, spp = n % 2 ? 4 : 3, tile = n < 2 ? 8 : 5;
  const pixels = new Uint16Array(W * H * spp);
  for (let i = 0; i < pixels.length; i++) pixels[i] = g.ri(0, 65535);
  const crop = { x: g.ri(0, 3), y: g.ri(0, 3), w: g.ri(9, 13), h: g.ri(7, 9) }, outW = g.ri(2, 7), outH = g.ri(2, 7);
  const A = Core.newBoxAcc(crop.x, crop.y, crop.w, crop.h, outW, outH, 3);
  for (let ty = 0; ty < H; ty += tile) {
    for (let tx = 0; tx < W; tx += tile) {
      // A block's data starts at its own top-left sample, and its stride is that of the rows it was cut from.
      Core.accumulateBoxBlock({ data: pixels.subarray((ty * W + tx) * spp), x: tx, y: ty, w: Math.min(tile, W - tx), h: Math.min(tile, H - ty), stride: W * spp }, spp, A);
    }
  }
  return { in: { pixels: Array.from(pixels), W, H, spp, crop, outW, outH }, out: Array.from(Core.finishBoxAcc(A)) };
});

for (const [name, cases] of Object.entries(G)) if (name !== 'meta') console.log(name.padEnd(26), cases.length);
const kinds = {};
for (const c of G.hit_test) { const k = c.out.kind + (c.out.corner ? ':' + c.out.corner : '') + (c.out.row === null ? ':off' : ''); kinds[k] = (kinds[k] || 0) + 1; }
console.log('hit_test reaches', JSON.stringify(kinds), JSON.stringify(hitRules));
for (const [rule, count] of Object.entries(hitRules)) if (!count) throw new Error('hit_test never reaches: ' + rule);
for (const k of ['none', 'none:off', 'inside', 'empty', 'corner:nw', 'corner:ne', 'corner:sw', 'corner:se']) if (!kinds[k]) throw new Error('hit_test never reaches ' + k);

const reached = new Set();
for (const c of G.figure_ops) {
  const st = c.in[0], scale = st.style.scale, L = Core.computeLayout(st, c.in[1]);
  for (const op of c.out) {
    reached.add(op.role || op.k), op.role === 'label' && reached.add('label ' + op.anchor);
    if (op.role !== 'scalebar') continue;
    if (scale.mode === 'auto' && scale.lengthUm > 0 && op.lengthUm !== scale.lengthUm) reached.add('Auto with a length left over');
    if (op.barPx < 0.5 && op.w === 1) reached.add('bar under half a pixel');
    if (op.w === L.rows[op.row].panels[op.panel].w - 2 * Core.pctPx(L.panelH, scale.margin)) reached.add('bar at the fit limit');
  }
  st.rows.forEach((row, r) => {
    const crop = row.chain[0], off = Math.abs(crop.w / crop.h / st.zoomAspect - 1);
    if (off <= 0.0025 && L.rows[r].panels[0].w !== Math.round(L.panelH * st.zoomAspect)) reached.add('panel 1 inside the tolerance');
  });
  if (st.rows.length > 1) reached.add('several rows');
  if (c.out.length && !c.out.some(op => op.role === 'frame')) reached.add('no frame');
  if (c.out.length && !c.out.some(op => op.role === 'scalebar')) reached.add('no bar');
}
console.log('figure_ops reaches', JSON.stringify([...reached]));
for (const k of ['image', 'box', 'frame', 'label', 'label start', 'label end', 'scalebar', 'scaletext', 'several rows', 'no frame', 'no bar', 'Auto with a length left over', 'bar under half a pixel', 'bar at the fit limit', 'panel 1 inside the tolerance']) if (!reached.has(k)) throw new Error('figure_ops never reaches ' + k);

const text = JSON.stringify(G);
const gz = zlib.gzipSync(Buffer.from(text, 'utf8'), { level: 9 });
fs.mkdirSync(path.dirname(OUT), { recursive: true });
fs.writeFileSync(OUT, gz);
console.log(`${text.length} bytes of JSON, ${gz.length} bytes gzipped, written to ${OUT}`);
