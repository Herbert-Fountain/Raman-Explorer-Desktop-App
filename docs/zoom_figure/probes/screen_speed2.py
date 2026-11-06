"""Screen over DIC plus 3 stains at 2 Mpx: float32 product form, contrast through a 16-bit table, cv2 for the arithmetic,
3 colour planes on 3 threads. Compared against the float definition. Synthetic data, nothing from the repo."""
import time, cv2, numpy as np
from concurrent.futures import ThreadPoolExecutor
H, W = 1414, 1414
rng = np.random.default_rng(1)
def sm(a):  # real images are smooth; random pixels are the worst case for nothing here but keep it honest
    return a
gray = (rng.random((H, W), dtype=np.float32) * 60000)
stains = [(rng.random((H, W), dtype=np.float32) * 60000) for _ in range(3)]
colors = np.array([[40, 90, 255], [0, 220, 0], [255, 40, 40]], dtype=np.float32) / 255.0
lv = [(5000.0, 56000.0), (100.0, 40000.0), (100.0, 50000.0), (100.0, 30000.0)]
gamma = 1.5
def table(lo, hi, g):
    x = np.arange(65536, dtype=np.float32)
    t = np.clip((x - lo) / (hi - lo), 0, 1)
    return t ** (1 / g) if g != 1 else t
gray16, stains16 = gray.astype(np.uint16), [s.astype(np.uint16) for s in stains]
one = np.ones((H, W), np.float32)
pool = ThreadPoolExecutor(3)
def inv(v, c):  # 1 - v c
    return cv2.addWeighted(v, -float(c), one, 0, 1.0)
def plane(k, v0, vs):
    p = cv2.subtract(one, v0)
    for v, c in zip(vs, colors):
        if c[k] > 0:
            p = cv2.multiply(p, inv(v, c[k]))
    return cv2.convertScaleAbs(cv2.subtract(one, p), alpha=255.0)
a255 = np.full((H, W), 255, np.uint8)
def full():
    vs = [np.take(table(*l, gamma), s) for s, l in zip(stains16, lv[1:])]
    v0 = np.take(table(*lv[0], gamma), gray16)
    r, g, b = pool.map(lambda k: plane(k, v0, vs), range(3))
    return cv2.merge((b, g, r, a255))
# one stain changed: rest product per plane cached
vs0 = [np.take(table(*l, gamma), s) for s, l in zip(stains16, lv[1:])]
v00 = np.take(table(*lv[0], gamma), gray16)
def rest_of(k):
    p = cv2.subtract(one, v00)
    for v, c in zip(vs0[1:], colors[1:]):
        if c[k] > 0:
            p = cv2.multiply(p, inv(v, c[k]))
    return p
rest = list(pool.map(rest_of, range(3)))
def tick():
    v = np.take(table(*lv[1], gamma), stains16[0])
    def one_plane(k):
        p = cv2.multiply(rest[k], inv(v, colors[0][k])) if colors[0][k] > 0 else rest[k]
        return cv2.convertScaleAbs(cv2.subtract(one, p), alpha=255.0)
    r, g, b = pool.map(one_plane, range(3))
    return cv2.merge((b, g, r, a255))
def naive():
    out = []
    t0 = np.clip((gray - lv[0][0]) / (lv[0][1] - lv[0][0]), 0, 1) ** (1 / gamma)
    out = [t0.copy(), t0.copy(), t0.copy()]
    for s, l, c in zip(stains, lv[1:], colors):
        v = np.clip((s - l[0]) / (l[1] - l[0]), 0, 1) ** (1 / gamma)
        for k in range(3):
            out[k] = 1 - (1 - out[k]) * (1 - v * c[k])
    return np.rint(np.clip(np.dstack(out), 0, 1) * 255).astype(np.uint8)
def timed(fn, n=9):
    ts = []
    for _ in range(n):
        t0 = time.perf_counter(); r = fn(); ts.append(time.perf_counter() - t0)
    ts.sort()
    return round(1000 * ts[n // 2], 1), round(1000 * ts[-1], 1), r
print("naive numpy float (median, worst ms):", timed(naive, 5)[:2])
ms = timed(full); print("table + cv2 + 3 threads, every channel:", ms[:2]); b = ms[2]
ms = timed(tick); print("contrast tick, one stain changed, cached rest:", ms[:2])
a = naive()
d = np.abs(a.astype(int) - b[..., [2, 1, 0]].astype(int))
print("max 8-bit difference against the float definition:", int(d.max()), "fraction differing:", round(float((d > 0).mean()), 4))
