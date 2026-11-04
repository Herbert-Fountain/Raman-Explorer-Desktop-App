"""What the real tool does with a real mouse, for the canvas to be held to. Run by hand, and only when the tool changes.

    .venv\\Scripts\\python.exe -B tools\\zoomfigure_html\\gen_pointer_replay.py

Writes ``src/raman/session/testdata/zoom_pointer.json``, which ``raman.app.zoom_eval.replay`` plays back through the Qt
canvas. The tests need neither Chrome nor the HTML. Nothing in it comes from the Python port: every chain, selection and
panel height is read back from ``ZoomFigure.html`` running in headless Chrome, after real ``Input.dispatchMouseEvent``
input, and every point is what the page's own ``pointer`` listeners saw.

It talks to Chrome over the DevTools protocol with the standard library alone, because Playwright is not in the repo's
venv. ``tests/test_zoomfigure.py`` shows how the page is driven and is not imported, since it writes to its folder on
import. Chrome starts with a fresh ``--user-data-dir`` under ``%TEMP%\\raman_zoom_eval``, so the operator's own profile
and any Chrome already open are left alone, and it is stopped by its own process id and never by name.

The gestures are seeded and aimed at what hurts: corners at and past the hit tolerance, resize handles, clamps at the
parent's edge, the drag threshold, a tiny box, a box that fills its panel, a press off every panel, and the last panel.
They run in sets, because each set's gestures go on from where the last one left the boxes.
"""
from __future__ import annotations

import argparse
import base64
import collections
import hashlib
import http.client
import json
import os
import random
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit

import numpy as np
import tifffile

HERE = Path(__file__).resolve().parent
TOOL = HERE / "ZoomFigure.html"
OUT = HERE.parent.parent / "src" / "raman" / "session" / "testdata" / "zoom_pointer.json"
RUNS = Path(tempfile.gettempdir()) / "raman_zoom_eval"
SEED = 18

_CHROME = (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
           r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
           r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
           r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")
_START_S = 30
_CALL_S = 120
_ARROWS = {"Left": 37, "Up": 38, "Right": 39, "Down": 40}
_WINDOWS = ((1280, 800), (1280, 260), (800, 260), (600, 800), (500, 200))   # so that width, height, or neither binds
_SHIFT = 8                  # the protocol's modifier bit

_WATCH = """(() => {
  window.__seen = [];
  const fig = document.getElementById('fig');
  for (const kind of ['pointerdown', 'pointermove', 'pointerup'])
    fig.addEventListener(kind, e => {
      const r = fig.getBoundingClientRect();
      window.__seen.push([kind, e.clientX - r.left, e.clientY - r.top]);
    }, true);
})()"""
_PAINTED = "new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))"
_FIGURE_LEFT_TOP = ("(() => { const r = document.getElementById('fig').getBoundingClientRect(); "
                    "return [r.left, r.top]; })()")
_AVAILABLE = """(() => {
  const stage = document.getElementById('stage'), cs = getComputedStyle(stage), s = window.devicePixelRatio || 1;
  const pad = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
  const padV = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
  return [Math.max(40, stage.clientWidth - pad) * s, Math.max(40, stage.clientHeight - padV) * s];
})()"""


class _WebSocket:
    """A text-only client, enough for the protocol. Chrome accepts a connection with no Origin header."""

    def __init__(self, url):
        parts = urlsplit(url)
        self.sock = socket.create_connection((parts.hostname, parts.port), timeout=_CALL_S)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        self.sock.sendall((f"GET {parts.path} HTTP/1.1\r\nHost: {parts.netloc}\r\nUpgrade: websocket\r\n"
                           f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
                          .encode("ascii"))
        answer = b""
        while b"\r\n\r\n" not in answer:
            answer += self.sock.recv(4096)
        if b" 101 " not in answer.split(b"\r\n", 1)[0]:
            raise ConnectionError(f"Chrome refused the connection: {answer[:200]!r}")

    def _take(self, n):
        got = b""
        while len(got) < n:
            chunk = self.sock.recv(n - len(got))
            if not chunk:
                raise ConnectionError("Chrome closed the connection")
            got += chunk
        return got

    def send(self, text):
        data, mask = text.encode("utf-8"), os.urandom(4)
        n = len(data)
        head = bytes([0x81])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(data)))

    def receive(self):
        parts = []
        while True:
            first, second = self._take(2)
            n = second & 0x7f
            if n == 126:
                n = struct.unpack(">H", self._take(2))[0]
            elif n == 127:
                n = struct.unpack(">Q", self._take(8))[0]
            payload = self._take(n)
            opcode = first & 0x0f
            if opcode in (0, 1):
                parts.append(payload)
                if first & 0x80:
                    return b"".join(parts).decode("utf-8")
            elif opcode == 8:
                raise ConnectionError("Chrome closed the connection")

    def close(self):
        self.sock.close()


class _Chrome:
    """Headless Chrome on a profile of its own, stopped by its own process id."""

    def __init__(self, folder):
        path = next((p for p in _CHROME if os.path.isfile(p)), None)
        if path is None:
            raise RuntimeError(f"no Chrome or Edge at any of {_CHROME}")
        self.profile = Path(folder) / "profile"
        self.proc = subprocess.Popen(
            [path, "--headless=new", "--remote-debugging-port=0", f"--user-data-dir={self.profile}", "--no-first-run",
             "--no-default-browser-check", "--disable-extensions", "--disable-background-networking", "--disable-sync",
             "--allow-file-access-from-files", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        port_file, deadline = self.profile / "DevToolsActivePort", time.monotonic() + _START_S
        while not port_file.is_file() or len(port_file.read_text().split()) < 2:
            if time.monotonic() > deadline or self.proc.poll() is not None:
                raise RuntimeError(f"Chrome gave no debugging port within {_START_S} s (exit {self.proc.poll()})")
            time.sleep(0.05)
        self.port = int(port_file.read_text().split()[0])
        self.version = self._http("GET", "/json/version")["Browser"]

    def _http(self, method, path):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=_CALL_S)
        try:
            connection.request(method, path)
            body = connection.getresponse().read().decode("utf-8")
        finally:
            connection.close()
        return json.loads(body) if body.lstrip().startswith("{") else body

    def new_page(self):
        target = self._http("PUT", "/json/new?about:blank")
        return target["id"], _WebSocket(target["webSocketDebuggerUrl"])

    def close_page(self, target_id):
        self._http("GET", f"/json/close/{target_id}")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()


class _Page:
    """One tab with the real tool open, and the mouse."""

    def __init__(self, chrome, width, height, dpr):
        self.chrome = chrome
        self.target, self.ws = chrome.new_page()
        self.problems = []
        self._next = 0
        self.dpr = dpr
        for domain in ("Page", "Runtime", "DOM"):
            self.call(f"{domain}.enable")
        self.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=dpr, mobile=False)
        self.call("Emulation.setFocusEmulationEnabled", enabled=True)
        self.call("Page.navigate", url=TOOL.as_uri())
        self._wait("window.ZoomFigure && ZoomFigure.engineMode() !== null")

    def call(self, method, **params):
        self._next += 1
        self.ws.send(json.dumps({"id": self._next, "method": method, "params": params}))
        while True:
            message = json.loads(self.ws.receive())
            if message.get("id") == self._next:
                if "error" in message:
                    raise RuntimeError(f"{method} {params}: {message['error']}")
                return message.get("result", {})
            if message.get("method") == "Runtime.exceptionThrown":
                self.problems.append(json.dumps(message["params"])[:300])
            elif (message.get("method") == "Runtime.consoleAPICalled"
                  and message["params"]["type"] in ("error", "warning")):
                self.problems.append(json.dumps(message["params"]["args"])[:300])

    def evaluate(self, expression, wait=False):
        result = self.call("Runtime.evaluate", expression=expression, awaitPromise=wait, returnByValue=True)
        if "exceptionDetails" in result:
            raise RuntimeError(f"{expression}: {result['exceptionDetails']}")
        return result["result"].get("value")

    def _wait(self, condition, timeout_s=_CALL_S):
        deadline = time.monotonic() + timeout_s
        while not self.evaluate(f"!!({condition})"):
            if time.monotonic() > deadline:
                raise TimeoutError(condition)
            time.sleep(0.05)

    def idle(self):
        self.evaluate("ZoomFigure.whenIdle()", wait=True)

    def open_file(self, path, selector):
        rows = self.evaluate("ZoomFigure.getState().rows.length")
        root = self.call("DOM.getDocument")["root"]["nodeId"]
        node = self.call("DOM.querySelector", nodeId=root, selector=selector)["nodeId"]
        self.call("DOM.setFileInputFiles", files=[str(path)], nodeId=node)
        self._wait(f"ZoomFigure.getState().rows.length > {rows}")
        self.idle()

    def state(self):
        return self.evaluate("ZoomFigure.getState()")

    def set_state(self, state):
        self.evaluate(f"ZoomFigure.setState({json.dumps(state)})", wait=True)
        self.idle()

    def panels(self):
        """Each row's panels, in CSS pixels from the figure's corner."""
        left, top = self.evaluate(_FIGURE_LEFT_TOP)
        layout = self.evaluate("ZoomFigure.layout()")
        return [[{**p, "x": p["left"] - left, "y": p["top"] - top} for p in row] for row in layout["rows"]]

    def _mouse(self, kind, x, y, pressed):
        left, top = self.evaluate(_FIGURE_LEFT_TOP)
        self.call("Input.dispatchMouseEvent", type=kind, x=left + x, y=top + y, button="left" if pressed else "none",
                  buttons=1 if pressed else 0, clickCount=1 if pressed else 0)

    def drag(self, points):
        """Hover to the first point, press, a move to each of the rest with a paint after each, as the tool reads its
        layout from its last paint, and release. Returns the points the page saw."""
        self._mouse("mouseMoved", *points[0], False)
        self.evaluate("window.__seen = []")
        left, top = self.evaluate(_FIGURE_LEFT_TOP)
        self.call("Input.dispatchMouseEvent", type="mousePressed", x=left + points[0][0], y=top + points[0][1],
                  button="left", buttons=1, clickCount=1)
        self.evaluate(_PAINTED, wait=True)
        for x, y in points[1:]:
            self._mouse("mouseMoved", x, y, True)
            self.evaluate(_PAINTED, wait=True)
        left, top = self.evaluate(_FIGURE_LEFT_TOP)
        self.call("Input.dispatchMouseEvent", type="mouseReleased", x=left + points[-1][0], y=top + points[-1][1],
                  button="left", buttons=0, clickCount=1)
        self.idle()
        return [[x, y] for kind, x, y in self.evaluate("window.__seen") if kind != "pointerup"]

    def arrow(self, name, shift):
        code = _ARROWS[name]
        modifiers = _SHIFT if shift else 0
        for kind in ("rawKeyDown", "keyUp"):
            self.call("Input.dispatchKeyEvent", type=kind, modifiers=modifiers, windowsVirtualKeyCode=code,
                      nativeVirtualKeyCode=code, key=f"Arrow{name}", code=f"Arrow{name}")
        self.idle()

    def close(self):
        self.ws.close()
        self.chrome.close_page(self.target)


def _write_tiff(path, width, height, seed):
    data = np.random.default_rng(seed).integers(1000, 60000, (height, width), dtype=np.uint16)
    tifffile.imwrite(path, data, tile=(256, 256), metadata=None)


def _kept_state(state):
    """What the canvas and the layout read of the tool's document."""
    keep = ("nPanels", "zoomAspect", "panel1Mode", "pixelLinked", "pixelSize", "style")
    rows = [{k: row.get(k) for k in ("id", "label", "width", "height", "chain", "pixelSize")} for row in state["rows"]]
    return {**{k: state.get(k) for k in keep}, "rows": rows}


class _Gestures:
    """Aims from what the tool says now, and asks the real tool what came of each gesture."""

    def __init__(self, page, rng, dpr):
        self.page, self.rng, self.dpr = page, rng, dpr
        self.done = []

    def _device(self, x, y):
        """On a device pixel, as a real pointer is."""
        return [round(x * self.dpr) / self.dpr, round(y * self.dpr) / self.dpr]

    def _box(self, row, panel):
        """Box ``panel + 1`` on its panel, in CSS pixels from the figure's corner, and the panel."""
        p = self.page.panels()[row][panel]
        b = self.page.state()["rows"][row]["chain"][panel + 1]
        c = p["crop"]
        sx, sy = p["width"] / c["w"], p["height"] / c["h"]
        x0, y0 = p["x"] + (b["x"] - c["x"]) * sx, p["y"] + (b["y"] - c["y"]) * sy
        return (x0, y0, x0 + b["w"] * sx, y0 + b["h"] * sy), p

    def _run(self, name, points):
        points = [self._device(x, y) for x, y in points]
        before = self.page.state()["rows"]
        seen = self.page.drag(points)
        state = self.page.state()
        chains = [row["chain"] for row in state["rows"]]
        self.done.append({"name": f"{len(self.done):02d} {name}", "points": seen, "chain": chains,
                          "selection": self.page.evaluate("ZoomFigure.selection()"),
                          "panel_h": self.page.evaluate("ZoomFigure.layout().panelH"),
                          "changed": chains != [row["chain"] for row in before]})

    def _walk(self, start, end, steps):
        """A wandering path from ``start`` to ``end``, so a clamp met on the way cannot stick."""
        xs = np.linspace(start[0], end[0], steps + 1)[1:]
        ys = np.linspace(start[1], end[1], steps + 1)[1:]
        wobble = [(self.rng.uniform(-6, 6), self.rng.uniform(-6, 6)) for _ in range(steps - 1)] + [(0, 0)]
        return [start] + [(x + dx, y + dy) for x, y, (dx, dy) in zip(xs, ys, wobble)]

    def inside(self, row=0, panel=0):
        (x0, y0, x1, y1), _p = self._box(row, panel)
        at = ((x0 + x1) / 2, (y0 + y1) / 2)
        end = (at[0] + self.rng.uniform(-50, 50), at[1] + self.rng.uniform(-50, 50))
        self._run(f"move inside row {row} panel {panel}", self._walk(at, end, self.rng.randint(3, 6)))

    def clamped(self, row=0, panel=0):
        """Past the panel, past the figure, then partly back. A drag starts from the press, so nothing accumulates."""
        (x0, y0, x1, y1), p = self._box(row, panel)
        at = ((x0 + x1) / 2, (y0 + y1) / 2)
        far = (p["x"] + p["width"] + 200, p["y"] - 150)
        back = (p["x"] + p["width"] - 10, p["y"] + 20)
        self._run(f"clamped at the parent row {row} panel {panel}", [at, far, back])

    def corner(self, which, row=0, panel=0, off=(0, 0), out=True):
        (x0, y0, x1, y1), _p = self._box(row, panel)
        at = (x1 if which[1] == "e" else x0, y1 if which[0] == "s" else y0)
        toward = 1 if out else -1
        dx, dy = 25 * toward * (1 if which[1] == "e" else -1), 18 * toward * (1 if which[0] == "s" else -1)
        press = (at[0] + off[0], at[1] + off[1])
        self._run(f"corner {which} row {row} panel {panel} off {off} {'out' if out else 'in'}",
                  self._walk(press, (press[0] + dx, press[1] + dy), self.rng.randint(2, 4)))

    def tolerance(self, which, panel=0):
        """Exactly on the tolerance, which is a corner, then one device pixel past it, which is not. In CSS pixels."""
        (x0, y0, x1, y1), _p = self._box(0, panel)
        side = min(x1 - x0, y1 - y0)
        tol = min(8, max(3, side / 3))
        sign = 1 if which[1] == "e" else -1
        self.corner(which, panel=panel, off=(-sign * tol, 0))
        self.corner(which, panel=panel, off=(sign * (tol + 1 / self.dpr), 0))

    def draw(self, panel=0, toward=(1, 1), row=0):
        """Empty space in the panel, as far from the box as there is, and a new box towards ``toward``."""
        (x0, y0, x1, y1), p = self._box(row, panel)
        spots = [(p["x"] + p["width"] * fx, p["y"] + p["height"] * fy) for fx in (0.08, 0.92) for fy in (0.08, 0.92)]
        at = max(spots, key=lambda s: max(abs(s[0] - (x0 + x1) / 2), abs(s[1] - (y0 + y1) / 2)))
        end = (at[0] + toward[0] * self.rng.uniform(20, 70), at[1] + toward[1] * self.rng.uniform(20, 70))
        self._run(f"draw in panel {panel} row {row} toward {toward}", self._walk(at, end, 3))

    def threshold(self, panel=0):
        """Under 3 CSS pixels of the press nothing moves. A move past it counts from the press."""
        (x0, y0, x1, y1), _p = self._box(0, panel)
        at = ((x0 + x1) / 2, (y0 + y1) / 2)
        self._run("under the threshold", [at, (at[0] + 1, at[1] + 1), (at[0] + 2, at[1] + 2), (at[0], at[1] + 2)])
        (x0, y0, x1, y1), _p = self._box(0, panel)
        at = ((x0 + x1) / 2, (y0 + y1) / 2)
        self._run("just past the threshold", [at, (at[0] + 2, at[1] + 2), (at[0] + 3, at[1])])

    def last_panel(self, row=0):
        p = self.page.panels()[row][-1]
        at = (p["x"] + p["width"] / 2, p["y"] + p["height"] / 2)
        self._run(f"last panel row {row}", [at, (at[0] + 30, at[1] + 10)])

    def centre(self, row=0, panel=0):
        """The box back in the middle of its panel, so that what follows has room, which is also a move."""
        (x0, y0, x1, y1), p = self._box(row, panel)
        self._run(f"move inside row {row} panel {panel}, to the middle",
                  [((x0 + x1) / 2, (y0 + y1) / 2), (p["x"] + p["width"] / 2, p["y"] + p["height"] / 2)])

    def off_panel(self):
        """In the gap between two panels: nothing starts, and a drag onto a panel does nothing. A panel's range is
        half-open, so its right edge is the gap's first pixel."""
        panel = self.page.panels()[0][0]
        at = (panel["x"] + panel["width"], panel["y"] + panel["height"] / 2)
        self._run("off every panel", [at, (at[0] - 40, at[1])])

    def shrink(self, panel=0):
        """A corner dragged past the opposite one, down to the smallest box there is."""
        (x0, y0, x1, y1), _p = self._box(0, panel)
        self._run(f"shrink panel {panel}", [(x1, y1), ((x0 + x1) / 2, (y0 + y1) / 2), (x0 + 0.5, y0 + 0.5)])

    def tiny(self, panel=0):
        """A tiny box: inside it, within the 3 px grab just outside it, and on a handle sitting further out."""
        (x0, y0, x1, y1), _p = self._box(0, panel)
        at = ((x0 + x1) / 2, (y0 + y1) / 2)
        self._run("tiny, inside", [at, (at[0] + 30, at[1] + 20)])
        (x0, y0, x1, y1), _p = self._box(0, panel)
        self._run("tiny, within the grab", [(x1 + 2, y1 + 2), (x1 + 40, y1 + 15)])
        (x0, y0, x1, y1), _p = self._box(0, panel)
        self._run("tiny, on a handle", [(x1 + 6, y1 + 6), (x1 + 50, y1 + 40)])

    def creep(self):
        """A new box on panel 1 grown a pixel at a time. Its whole-pixel shape keeps missing the nominal aspect, so its
        panel changes width, the panel height moves to fit, and panel 1 moves under the pointer during the drag."""
        (x0, y0, x1, y1), p = self._box(0, 0)
        at = (p["x"] + p["width"] * 0.75, p["y"] + p["height"] * 0.75)
        self._run("creep, moving the panel under the pointer",
                  [at] + [(at[0] - 3 - k * 1.2, at[1] - 3 - k * 0.9) for k in range(12)])

    def fill_then_draw(self, panel=0):
        """A box dragged out to fill its panel has nowhere to go, so a drag inside it draws a new one."""
        (x0, y0, x1, y1), p = self._box(0, panel)
        self._run("nearly fill the panel", [(x0, y0), (p["x"] - 30, p["y"] - 30)])
        (x0, y0, x1, y1), p = self._box(0, panel)
        self._run("nearly fill the panel, the other corner",
                  [(x1, y1), (p["x"] + p["width"] + 30, p["y"] + p["height"] + 30)])
        at = (p["x"] + p["width"] * 0.4, p["y"] + p["height"] * 0.4)
        self._run("inside a filling box draws", [at, (at[0] + 30, at[1] + 30)])


def _make_set(chrome, folder, name, *, dpr, size, images, aspect=None, n_panels=None, plan, rng):
    page = _Page(chrome, size[0], size[1], dpr)
    try:
        for i, (w, h) in enumerate(images):
            path = folder / f"{name}_{i}.tif"
            _write_tiff(path, w, h, seed=1000 + i)
            page.open_file(path, "#fileOpen" if i == 0 else "#fileAdd")
        state = page.state()
        if n_panels is not None or aspect is not None:
            state["nPanels"] = n_panels or state["nPanels"]
            state["zoomAspect"] = aspect or state["zoomAspect"]
            for row in state["rows"]:
                row["chain"] = page.evaluate(
                    f"ZoomFigure.core.seedChain({row['width']}, {row['height']}, {state['nPanels']}, "
                    f"{state['zoomAspect']}, 'whole')")
            page.set_state(state)
        page.evaluate(_WATCH)
        start = {"name": name, "dpr": dpr, "available": page.evaluate(_AVAILABLE), "state": _kept_state(page.state()),
                 "selection": page.evaluate("ZoomFigure.selection()"),
                 "panel_h": page.evaluate("ZoomFigure.layout().panelH")}
        gestures = _Gestures(page, rng, dpr)
        plan(gestures)
        arrows = []
        for key, shift in (("Right", False), ("Down", True), ("Left", False)):
            page.arrow(key, shift)
            arrows.append({"key": key, "shift": shift, "chain": [row["chain"] for row in page.state()["rows"]],
                           "panel_h": page.evaluate("ZoomFigure.layout().panelH")})
        heights = []
        for width, height in _WINDOWS:
            page.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=dpr,
                      mobile=False)
            page.evaluate(_PAINTED, wait=True)
            page.idle()
            heights.append({"available": page.evaluate(_AVAILABLE),
                            "panel_h": page.evaluate("ZoomFigure.layout().panelH")})
        if page.problems:
            raise RuntimeError(f"the page reported problems in {name}: {page.problems}")
        return {**start, "gestures": gestures.done, "arrows": arrows, "heights": heights}
    finally:
        page.close()


def _plan_a(g):
    """Everything once, one well at scale 1, square boxes. Corners come while the box has room on every side."""
    for which in ("nw", "ne", "sw", "se"):
        g.corner(which, out=which in ("nw", "se"))
    g.tolerance("nw")
    g.tolerance("se", panel=1)
    g.draw(toward=(1, 1))
    g.draw(toward=(-1, 1))
    g.draw(toward=(1, -1), panel=1)
    g.threshold()
    g.last_panel()
    g.off_panel()
    for _ in range(3):
        g.inside()
    g.inside(panel=1)
    g.inside(panel=2)
    g.clamped()
    g.clamped(panel=1)
    g.centre()
    g.fill_then_draw()


def _plan_b(g):
    """Two wells of different shapes at Herb's scale, so panel 1 differs in width and the row in hand matters."""
    g.inside()
    g.inside(row=1)
    g.corner("se", row=1)
    g.corner("nw", row=0, off=(2, -2))
    g.corner("ne", row=1, panel=1, off=(-3, 3), out=False)
    g.corner("sw", row=0, panel=1)
    g.draw(row=1)
    g.draw(row=1, panel=1, toward=(-1, -1))
    g.last_panel(row=1)
    g.last_panel(row=0)
    g.inside(row=0, panel=2)
    g.threshold()
    g.tolerance("ne")
    g.off_panel()
    g.inside(row=1, panel=1)
    g.clamped(row=1)
    g.clamped(row=1, panel=2)


def _plan_c(g):
    """A wide aspect on a small image, whose whole-pixel crops miss the nominal aspect, so the layout moves in a
    drag."""
    g.corner("se", panel=1, out=False)
    g.corner("nw", panel=1, out=False)
    g.corner("se", panel=1, out=False)
    g.inside(panel=1)
    g.draw(panel=1, toward=(1, 1))
    g.draw(panel=0, toward=(-1, -1))
    g.corner("ne")
    g.corner("sw")
    g.clamped(panel=1)
    g.inside()
    g.creep()
    g.creep()


def _plan_d(g):
    """The tiny box, at Herb's scale, where 12 px of side is 18 device pixels. Growing box 1 from a handle leaves box 2
    at its smallest, so panel 2 has a tiny box as well."""
    g.shrink()
    g.tiny()
    g.tiny(panel=1)
    g.shrink()


_SETS = (("one well, scale 1", {"dpr": 1, "size": (1280, 800), "images": [(2400, 1800)], "plan": _plan_a}),
         ("two wells, scale 1.5", {"dpr": 1.5, "size": (1280, 900), "images": [(2400, 1800), (1500, 1600)],
                                   "plan": _plan_b}),
         ("aspect 4 to 3 on a small image", {"dpr": 1, "size": (1280, 800), "images": [(620, 500)], "aspect": 4 / 3,
                                             "n_panels": 3, "plan": _plan_c}),
         ("tiny boxes, scale 1.5", {"dpr": 1.5, "size": (1280, 800), "images": [(4000, 3000)], "plan": _plan_d}))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args(argv)
    RUNS.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="pointer_replay_", dir=RUNS))
    chrome = _Chrome(folder)
    rng = random.Random(SEED)
    try:
        sets = [_make_set(chrome, folder, name.replace(" ", "_").replace(",", ""), rng=rng, **spec)
                for name, spec in _SETS]
        version = chrome.version
    finally:
        chrome.stop()
        shutil.rmtree(folder, ignore_errors=True)
    for s in sets:
        s["name"] = s["name"].replace("_", " ")
    gestures = [g for s in sets for g in s["gestures"]]
    kinds = collections.Counter(g["name"].split(" ", 1)[1].split(" row ")[0].split(" off ")[0] for g in gestures)
    print(f"{version}: {len(gestures)} gestures, {sum(g['changed'] for g in gestures)} changed a box", flush=True)
    for kind, count in sorted(kinds.items()):
        print(f"  {count:3d} {kind}", flush=True)
    meta = {"tool_sha256_lf": hashlib.sha256(TOOL.read_bytes().replace(b"\r\n", b"\n")).hexdigest(), "browser": version,
            "seed": SEED}
    # One gesture a line, so a change in the tool reads as a short diff.
    lines = [f'{{"meta":{json.dumps(meta)},"sets":[']
    for i, s in enumerate(sets):
        head = {k: v for k, v in s.items() if k not in ("gestures", "arrows", "heights")}
        lines.append(f'{json.dumps(head, separators=(",", ":"))[:-1]},"gestures":[')
        lines.append(",\n".join(json.dumps(g, separators=(",", ":")) for g in s["gestures"]))
        lines.append(f'],"arrows":{json.dumps(s["arrows"], separators=(",", ":"))},'
                     f'"heights":{json.dumps(s["heights"], separators=(",", ":"))}}}'
                     + ("," if i < len(sets) - 1 else ""))
    lines.append("]}")
    text = "\n".join(lines) + "\n"
    json.loads(text)
    Path(args.out).write_text(text, encoding="ascii")
    print(f"{len(text)} bytes, written to {args.out}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
