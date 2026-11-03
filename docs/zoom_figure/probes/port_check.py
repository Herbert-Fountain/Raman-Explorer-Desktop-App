"""Differential check: is the ZoomFigure core portable to Python as is?

A throwaway spike for planning only. Reads the JS outputs dumped by core_probe.js and A2 from disk;
writes nothing outside the scratch folder.
"""
import json
import math
import sys
from pathlib import Path

import numpy as np
import tifffile

P = Path(sys.argv[1])
A2 = r"E:\11_2_26 Date\P5_10_27_26_A2_lyophilized.tif"


def jsround(x):
    return math.floor(x + 0.5)


def make(R):
    """All geometry with the rounding function R injected."""
    MIN_BOX = 16

    def clamp(v, a, b):
        return a if v < a else b if v > b else v

    def fit(want, aspect, maxW, maxH, minSize=MIN_BOX):
        minW = R(minSize * aspect if aspect >= 1 else minSize)
        w = max(R(want), minW)
        w = min(w, maxW)
        h = max(1, R(w / aspect))
        if h > maxH:
            h = maxH
            w = max(1, min(maxW, R(h * aspect)))
        return dict(w=max(1, w), h=max(1, h))

    def cip(b, p):
        b["w"] = min(b["w"], p["w"])
        b["h"] = min(b["h"], p["h"])
        b["x"] = clamp(b["x"], p["x"], p["x"] + p["w"] - b["w"])
        b["y"] = clamp(b["y"], p["y"], p["y"] + p["h"] - b["h"])
        return b

    def panel1(W, H, mode, cur=None):
        if mode == "square":
            s = min(W, H)
            return dict(x=(W - s) // 2, y=(H - s) // 2, w=s, h=s)
        if mode == "custom" and cur:
            return cip(dict(cur), dict(x=0, y=0, w=W, h=H))
        return dict(x=0, y=0, w=W, h=H)

    def seed_child(p, a):
        want = min(p["w"], p["h"] * a) / 3
        s = fit(want, a, p["w"], p["h"])
        return cip(dict(x=R(p["x"] + (p["w"] - s["w"]) / 2), y=R(p["y"] + (p["h"] - s["h"]) / 2), w=s["w"], h=s["h"]), p)

    def seed_chain(W, H, n, a, mode):
        ch = [panel1(W, H, mode)]
        for i in range(1, n):
            ch.append(seed_child(ch[i - 1], a))
        return ch

    def refit(ch, i, a):
        for j in range(i + 1, len(ch)):
            p, c = ch[j - 1], ch[j]
            if c["w"] > p["w"] or c["h"] > p["h"]:
                cx, cy = c["x"] + c["w"] / 2, c["y"] + c["h"] / 2
                s = fit(min(p["w"], p["h"] * a) / 3, a, p["w"], p["h"])
                c["w"], c["h"] = s["w"], s["h"]
                c["x"], c["y"] = R(cx - s["w"] / 2), R(cy - s["h"] / 2)
            cip(c, p)
        return ch

    def bounds(ch, i, W, H):
        return dict(x=0, y=0, w=W, h=H) if i == 0 else ch[i - 1]

    def move(orig, i, dx, dy, W, H):
        ch = [dict(b) for b in orig]
        p, b = bounds(ch, i, W, H), ch[i]
        nx = clamp(R(b["x"] + dx), p["x"], p["x"] + p["w"] - b["w"])
        ny = clamp(R(b["y"] + dy), p["y"], p["y"] + p["h"] - b["h"])
        ax, ay = nx - b["x"], ny - b["y"]
        for j in range(i, len(ch)):
            ch[j]["x"] += ax
            ch[j]["y"] += ay
        return ch

    def anchor(ax, ay, px, py, parent, a):
        dx = 1 if px >= ax else -1
        dy = 1 if py >= ay else -1
        maxW = parent["x"] + parent["w"] - ax if dx > 0 else ax - parent["x"]
        maxH = parent["y"] + parent["h"] - ay if dy > 0 else ay - parent["y"]
        want = max(abs(px - ax), abs(py - ay) * a)
        s = fit(want, a, max(1, maxW), max(1, maxH))
        smin = fit(0, a, parent["w"], parent["h"])
        if s["w"] < smin["w"] or s["h"] < smin["h"]:
            s = smin
        return cip(dict(x=R(ax if dx > 0 else ax - s["w"]), y=R(ay if dy > 0 else ay - s["h"]), w=s["w"], h=s["h"]), parent)

    def resize(orig, i, box, a, W, H):
        ch = [dict(b) for b in orig]
        p = bounds(ch, i, W, H)
        ch[i] = cip(dict(x=R(box["x"]), y=R(box["y"]), w=max(1, R(box["w"])), h=max(1, R(box["h"]))), p)
        return refit(ch, i, a)

    def draw(orig, i, box, a, W, H):
        ch = [dict(b) for b in orig]
        old = ch[i]
        dx = R((box["x"] + box["w"] / 2) - (old["x"] + old["w"] / 2))
        dy = R((box["y"] + box["h"] / 2) - (old["y"] + old["h"] / 2))
        ch[i] = dict(box)
        for j in range(i + 1, len(ch)):
            ch[j]["x"] += dx
            ch[j]["y"] += dy
        return refit(ch, i, a)

    def aspect(ch, a):
        ch = [dict(b) for b in ch]
        for i in range(1, len(ch)):
            b, p = ch[i], ch[i - 1]
            cx, cy = b["x"] + b["w"] / 2, b["y"] + b["h"] / 2
            s = fit(math.sqrt(b["w"] * b["h"] * a), a, p["w"], p["h"])
            ch[i] = cip(dict(x=R(cx - s["w"] / 2), y=R(cy - s["h"] / 2), w=s["w"], h=s["h"]), p)
        return ch

    def pct(H, p, allow=False):
        if not p > 0:
            return 0 if allow else 1
        return max(1, R(H * p / 100))

    def layout(st, panelH):
        s = st["style"]
        H = max(1, R(panelH))
        gap, margin = pct(H, s["gap"], True), pct(H, s["margin"], True)
        n = st["nPanels"]
        out = []
        y = margin
        maxW = 0

        def wof(row, i):
            c = row["chain"][i]
            own = c["w"] / c["h"]
            ratio = own if i == 0 or abs(own / st["zoomAspect"] - 1) > 0.0025 else st["zoomAspect"]
            return max(1, R(H * ratio))

        def rw(row):
            t = 2 * margin + (n - 1) * gap
            for i in range(n):
                t += wof(row, i)
            return t

        for row in st["rows"]:
            maxW = max(maxW, rw(row))
        for row in st["rows"]:
            x = margin + (0 if s["rowAlign"] == "left" else maxW - rw(row))
            ps = []
            for i in range(n):
                w = wof(row, i)
                ps.append(dict(x=x, y=y, w=w, h=H, crop=row["chain"][i]))
                x += w + gap
            out.append(dict(y=y, panels=ps, width=x - gap + margin))
            y += H + gap
        return dict(W=maxW, H=y - gap + margin if out else 0, panelH=H, gap=gap, margin=margin, rows=out,
                    frame=pct(H, s["frameT"], True), box=pct(H, s["boxT"]))

    def nice(t):
        if not t > 0:
            return 1
        e = math.floor(math.log10(t))
        best, bd = None, math.inf
        for k in range(e - 1, e + 2):
            for m in (1, 2, 5):
                c = float(f"{m * 10.0 ** k:.2e}")
                d = abs(math.log(c / t))
                if d < bd:
                    bd, best = d, c
        return best

    def num(v):
        return str(int(v)) if v == int(v) else repr(v)

    def fmt(L):
        if L >= 1000 and L % 1000 == 0:
            return num(L / 1000) + " mm"
        return num(float(f"{L:.5e}")) + " \u00b5m"

    def ops(st, L):
        out = []
        s = st["style"]
        H = L["panelH"]
        for ri, lr in enumerate(L["rows"]):
            row = st["rows"][ri]
            for i, p in enumerate(lr["panels"]):
                out.append(dict(k="image", row=ri, panel=i, x=p["x"], y=p["y"], w=p["w"], h=p["h"]))
            for i, p in enumerate(lr["panels"]):
                if i + 1 < st["nPanels"]:
                    b, c = row["chain"][i + 1], p["crop"]
                    sx, sy = p["w"] / c["w"], p["h"] / c["h"]
                    x0, x1 = R((b["x"] - c["x"]) * sx), R((b["x"] + b["w"] - c["x"]) * sx)
                    y0, y1 = R((b["y"] - c["y"]) * sy), R((b["y"] + b["h"] - c["y"]) * sy)
                    out.append(dict(k="stroke", role="box", x=p["x"] + x0, y=p["y"] + y0, w=max(1, x1 - x0), h=max(1, y1 - y0), t=L["box"], color=s["frameColors"][i + 1]))
                if L["frame"] > 0:
                    out.append(dict(k="stroke", role="frame", x=p["x"], y=p["y"], w=p["w"], h=p["h"], t=L["frame"], color=s["frameColors"][i]))
            if row["label"]:
                lb, p = s["label"], lr["panels"][0]
                size, ins = pct(H, lb["size"]), pct(H, lb["inset"], True)
                right, bottom = lb["corner"] in ("tr", "br"), lb["corner"] in ("bl", "br")
                out.append(dict(k="text", role="label", row=ri, panel=0, text=row["label"], size=size, bold=bool(lb["bold"]), color=lb["color"], anchor="end" if right else "start",
                                x=p["x"] + p["w"] - ins if right else p["x"] + ins, y=p["y"] + p["h"] - ins if bottom else p["y"] + ins + R(size * 0.72)))
            for i, p in enumerate(lr["panels"]):
                pv = s["scale"]["panels"]
                vis = i == st["nPanels"] - 1 if pv == "last" or not isinstance(pv, list) else i in pv
                if not vis:
                    continue
                px = st["pixelSize"]
                if not (px and px > 0):
                    continue
                c, sc = row["chain"][i], s["scale"]
                Lum = sc["lengthUm"] if sc["mode"] == "manual" and sc["lengthUm"] and sc["lengthUm"] > 0 else nice(0.25 * c["w"] * px)
                barPx = Lum / px * (p["w"] / c["w"])
                label = fmt(Lum)
                m, w = pct(H, sc["margin"]), max(1, R(barPx))
                thick, tsize, g = pct(H, sc["thick"]), pct(H, sc["textSize"]), pct(H, sc["gap"], True)
                if not w <= p["w"] - 2 * m:
                    continue
                x1, x0 = p["x"] + p["w"] - m, p["x"] + p["w"] - m - w
                y1, y0 = p["y"] + H - m, p["y"] + H - m - thick
                out.append(dict(k="fill", role="scalebar", row=ri, panel=i, x=x0, y=y0, w=w, h=thick, color=sc["color"], lengthUm=Lum, barPx=barPx))
                approx = tsize * 0.56 * len(label)
                cx = min((x0 + x1) / 2, p["x"] + p["w"] - m - approx / 2)
                out.append(dict(k="text", role="scaletext", row=ri, panel=i, text=label, size=tsize, bold=False, color=sc["color"], anchor="middle", x=R(cx), y=y0 - g - R(tsize * 0.2)))
        return out

    return dict(fit=fit, seed=seed_chain, anchor=anchor, resize=resize, draw=draw, move=move, aspect=aspect, layout=layout, ops=ops, pct=pct)


def same(a, b):
    if isinstance(a, dict):
        return set(a) == set(b) and all(same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, float) or isinstance(b, float):
        return abs(a - b) <= 1e-9 * max(1, abs(a))
    return a == b


D = json.loads((P / "diff_cases.json").read_text(encoding="utf-8"))
report = {}
for name, R in (("floor(x+0.5)", jsround), ("python round()", round)):
    G = make(R)
    r = {}
    r["fitSize"] = (sum(same(G["fit"](*c[:4]), c[4]) for c in D["fit"]), len(D["fit"]))
    r["seedChain"] = (sum(same(G["seed"](c[0], c[1], c[2], c[3], c[4]), c[5]) for c in D["seed"]), len(D["seed"]))
    r["boxFromAnchor"] = (sum(same(G["anchor"](*c[:6]), c[6]) for c in D["anchor"]), len(D["anchor"]))
    r["resizeChain"] = (sum(same(G["resize"](*c[:6]), c[6]) for c in D["resize"]), len(D["resize"]))
    r["drawChain"] = (sum(same(G["draw"](*c[:6]), c[6]) for c in D["draw"]), len(D["draw"]))
    r["moveChain"] = (sum(same(G["move"](*c[:6]), c[6]) for c in D["move"]), len(D["move"]))
    r["changeAspect"] = (sum(same(G["aspect"](c[0], c[1]), c[2]) for c in D["aspect"]), len(D["aspect"]))
    okL = okO = 0
    for st, H, L, O in D["layout"]:
        gL = G["layout"](st, H)
        okL += same(gL, L)
        okO += same(G["ops"](st, gL), O)
    r["computeLayout"] = (okL, len(D["layout"]))
    r["figureOps"] = (okO, len(D["layout"]))
    report[name] = {k: f"{a}/{b}" for k, (a, b) in r.items()}

# Layout sizes across every allowed panel height.
pt = json.loads((P / "pct_table.json").read_text())
bad_py = 0
examples = []
G = make(round)
s = dict(gap=0.7, margin=1, frameT=0.8, boxT=0.7)
for H, gap, margin, frame, box, w in pt:
    got = (G["pct"](H, 0.7, True), G["pct"](H, 1, True), G["pct"](H, 0.8, True), G["pct"](H, 0.7))
    if got != (gap, margin, frame, box):
        bad_py += 1
        if len(examples) < 6:
            examples.append(dict(H=H, js=(gap, margin, frame, box), py=got))
report["pctPx default style H=16..8000, python round() differs at"] = f"{bad_py}/{len(pt)}"
report["pct examples"] = examples

# ---------- pixels
data = tifffile.imread(A2)
assert data.dtype == np.uint16


def box_axis(arr, outN, axis):
    """JS boxSrcTable, integer arithmetic, then a sum of weighted source lines."""
    n = arr.shape[axis]
    k = np.arange(n, dtype=np.int64)
    a = k * outN
    o = np.minimum(outN - 1, a // n)
    edge = (o + 1) * n
    frac = np.where((k + 1) * outN <= edge, 1.0, (edge - a) / outN)
    arr = np.moveaxis(arr, axis, 0)
    out = np.zeros((outN + 1,) + arr.shape[1:], dtype=np.float64)
    np.add.at(out, o, arr * frac.reshape((-1,) + (1,) * (arr.ndim - 1)))
    np.add.at(out, o + 1, arr * (1 - frac).reshape((-1,) + (1,) * (arr.ndim - 1)))
    return np.moveaxis(out[:outN], 0, axis)


def box_area(crop, outW, outH):
    h, w = crop.shape
    x = box_axis(crop.astype(np.float64), outW, 1)
    y = box_axis(x, outH, 0)
    return (y * ((outW / w) * (outH / h))).astype(np.float32)


def axis_table(start, length, srcN, outN, mode):
    s = length / outN
    lo = max(0, math.floor(start))
    hi = min(srcN - 1, math.ceil(start + length) - 1)
    rows = []
    for o in range(outN):
        if s >= 1:
            a = start + o * s
            b = a + s
            i0 = max(0, math.floor(a))
            i1 = min(srcN, math.ceil(b))
            if i1 <= i0:
                i0 = min(srcN - 1, i0)
                i1 = i0 + 1
            w = [max(0, min(b, i + 1) - max(a, i)) for i in range(i0, i1)]
            t = sum(w)
            if t <= 0:
                w[-1] = 1
                t = 1
            rows.append((i0, [v / t for v in w]))
        elif mode == "nearest":
            rows.append((max(lo, min(hi, math.floor(start + (o + 0.5) * s))), [1.0]))
        else:
            c = start + (o + 0.5) * s - 0.5
            i0 = math.floor(c)
            t = c - i0
            if i0 < lo:
                i0, t = lo, 0.0
            if i0 >= hi:
                i0, t = hi, 0.0
            rows.append((i0, [1 - t, t] if t > 0 and i0 + 1 <= hi else [1.0]))
    return rows


def resample_window(crop, outW, outH, mode, faithful=True):
    """JS resampleWindow. faithful=True mimics its Float32 intermediates exactly."""
    h, w = crop.shape
    tx, ty = axis_table(0, w, w, outW, mode), axis_table(0, h, h, outH, mode)
    src = crop.astype(np.float64)
    tmp = np.zeros((h, outW), np.float64)
    for ox, (f, wt) in enumerate(tx):
        col = np.zeros(h)
        for q, v in enumerate(wt):
            col += src[:, f + q] * v
        tmp[:, ox] = col
    if faithful:
        tmp = tmp.astype(np.float32)
        out = np.zeros((outH, outW), np.float32)
        for oy, (f, wt) in enumerate(ty):
            line = np.zeros(outW, np.float32)
            for q, v in enumerate(wt):
                line = (line.astype(np.float64) + tmp[f + q].astype(np.float64) * v).astype(np.float32)
            out[oy] = line
        return out
    out = np.zeros((outH, outW), np.float64)
    for oy, (f, wt) in enumerate(ty):
        for q, v in enumerate(wt):
            out[oy] += tmp[f + q] * v
    return out.astype(np.float32)


def map_gray(buf, c, faithful=True):
    lo, hi, g, inv = c["min"][0], c["max"][0], c.get("gamma", 1) or 1, bool(c.get("invert"))
    b = buf.astype(np.float64)
    if faithful and g == 1 and not inv:
        return np.rint(np.clip((b - lo) * (255 / max(1e-30, hi - lo)), 0, 255)).astype(np.uint8)
    t = np.clip((b - lo) * (1 / max(1e-30, hi - lo)), 0, 1)
    if g != 1:
        t = t ** (1 / g)
    if inv:
        t = 1 - t
    return np.rint(t * 255).astype(np.uint8)


out = json.loads((P / "probe_out.json").read_text(encoding="utf-8"))
pix = {}
for c in out["pixelCases"]:
    crop = data[c["y"]:c["y"] + c["h"], c["x"]:c["x"] + c["w"]]
    outW, outH = c["outW"], c["outH"]
    js = np.fromfile(P / (c["name"] + ".f32"), dtype=np.float32).reshape(outH, outW)
    if c["w"] >= outW and c["h"] >= outH:
        py = box_area(crop, outW, outH)
        py_naive = py
    else:
        py = resample_window(crop, outW, outH, c["mode"], True)
        py_naive = resample_window(crop, outW, outH, c["mode"], False)
    row = dict(float_max_abs_diff=float(np.abs(py.astype(np.float64) - js).max()), float_mean_abs_diff=float(np.abs(py.astype(np.float64) - js).mean()))
    for k in ("full", "gamma"):
        ju = np.fromfile(P / f"{c['name']}.{k}.u8", dtype=np.uint8).reshape(outH, outW)
        pu = map_gray(py, out["pixelContrast"][k], True)
        nu = map_gray(py_naive, out["pixelContrast"][k], False)
        tru = (np.clip((py_naive.astype(np.float64) - out["pixelContrast"][k]["min"][0]) / (out["pixelContrast"][k]["max"][0] - out["pixelContrast"][k]["min"][0]), 0, 1) * 255).astype(np.uint8)
        row[k] = dict(px=int(ju.size), faithful_mismatch=int((pu != ju).sum()), faithful_maxdiff=int(np.abs(pu.astype(int) - ju).max()),
                      naive_mismatch=int((nu != ju).sum()), naive_maxdiff=int(np.abs(nu.astype(int) - ju).max()),
                      truncating_cast_mismatch=int((tru != ju).sum()))
    pix[c["name"]] = row
report["pixels"] = pix
(P / "port_report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
print(json.dumps(report, indent=1))
