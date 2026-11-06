"""replay.py — does the same drag end with the same boxes as the real tool?

``tools/zoomfigure_html/gen_pointer_replay.py`` drives the real ``ZoomFigure.html`` in headless Chrome with a real mouse
and writes what came of it to ``src/raman/session/testdata/zoom_pointer.json``. This plays those points back through
``sendEvent`` on the real canvas, on the same figure at the same scale, and compares boxes, selection and panel height.
It covers the logic of a drag, not how one feels.

:class:`ReplayFigure` is what the real panel will be to the canvas: a chain that comes back through ``box_changed`` goes
into the document, and the layout and the drawing list are made again from that. A real display at scale 1.5 is not to
be had here, so a set at another scale has the canvas told so, which is all a pointer's arithmetic reads.

Run it, with ``src`` on ``PYTHONPATH`` and under the repo's venv. It writes ``pointer_replay.json``, each gesture that
differed with both sets of boxes, and exits non-zero if any did:

    .venv\\Scripts\\python.exe -B -m raman.app.zoom_eval.replay --out %TEMP%\\raman_zoom_eval\\replay

No Qt at import, because the rig has to set the environment first.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from raman.session import zoom_geometry as zg

POINTER_FILE = Path(zg.__file__).parent / "testdata" / "zoom_pointer.json"
_CANVAS_SIZE = (1400, 960)     # room for what a set was told it had: its own numbers, not this, fit its figure


def load(path=POINTER_FILE) -> list[dict]:
    """The sets of gestures, each with its figure, its scale and what the tool made of it."""
    with open(path, encoding="ascii") as fh:
        return json.load(fh)["sets"]


class ReplayFigure:
    """A hidden canvas showing one set's figure, kept up to date as the real panel will keep it.

    ``images`` is what the canvas paints panels from, a mapping or a callable returning one, or nothing for gray."""

    def __init__(self, replay_set, images=None):
        from qtpy.QtCore import Qt

        from raman.app.zoom_figure_canvas import ZoomCanvas
        self.set = replay_set
        self.state = json.loads(json.dumps(replay_set["state"]))
        self.images = {} if images is None else images
        self.finished = []
        self.canvas = ZoomCanvas()
        self.canvas.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
        self.canvas.devicePixelRatioF = lambda: replay_set["dpr"]
        self.canvas.box_changed.connect(self._take_chain)
        self.canvas.resize(*_CANVAS_SIZE)
        self.canvas.show()
        self.sync()

    def _take_chain(self, well, chain, finished):
        for row in self.state["rows"]:
            if row["id"] == well:
                row["chain"] = chain
        if finished:
            self.finished.append(chain)
        self.sync()

    def sync(self):
        from raman.app.zoom_figure_canvas import CanvasStatus
        self.layout = zg.compute_layout(self.state, zg.preview_panel_height(self.state, *self.set["available"]))
        self.canvas.set_view(CanvasStatus(state=self.state), self.layout, zg.figure_ops(self.state, self.layout),
                             self.images)

    def close(self):
        from qtpy.QtWidgets import QApplication
        self.canvas.close()
        self.canvas.deleteLater()
        QApplication.processEvents()


def spot(figure, point):
    """A point in CSS pixels from the figure's corner, as the page saw it, in the canvas's own coordinates."""
    from qtpy.QtCore import QPointF
    ox, oy = figure.canvas.figure_origin()
    dpr = figure.canvas.devicePixelRatioF()
    return QPointF(point[0] + ox / dpr, point[1] + oy / dpr)


def drag_on(figure, points):
    """``gui_flows.drag_on``, for points with fractions: a real pointer at 150% lands between logical pixels. Press at
    the first, a move with the button held to each after it, release at the last, all through ``sendEvent``."""
    from qtpy.QtCore import QEvent, Qt

    from raman.app import gui_flows
    left, canvas = Qt.MouseButton.LeftButton, figure.canvas
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonPress, spot(figure, points[0]), left, left)
    for point in points[1:]:
        gui_flows._send_mouse(canvas, QEvent.Type.MouseMove, spot(figure, point), Qt.MouseButton.NoButton, left)
    gui_flows._send_mouse(canvas, QEvent.Type.MouseButtonRelease, spot(figure, points[-1]), left,
                          Qt.MouseButton.NoButton)


def chain_of(figure) -> list:
    """Every row's boxes, so a drag on one row that also moved another reads as wrong."""
    return [row["chain"] for row in figure.state["rows"]]


def selection_of(figure) -> dict:
    row, box = figure.canvas.selected
    return {"row": row, "box": box}


def press_arrow(figure, key, shift):
    """An arrow through the canvas's own key handling. ``key`` is ``Left``, ``Up``, ``Right`` or ``Down``."""
    from qtpy.QtCore import Qt
    from qtpy.QtTest import QTest
    modifier = Qt.KeyboardModifier.ShiftModifier if shift else Qt.KeyboardModifier.NoModifier
    QTest.keyClick(figure.canvas, getattr(Qt.Key, f"Key_{key}"), modifier)


def differences(replay_set) -> list[dict]:
    """Each gesture of a set whose boxes, selection or panel height differ from the tool's, with both."""
    figure = ReplayFigure(replay_set)
    found = []
    try:
        for g in replay_set["gestures"]:
            drag_on(figure, g["points"])
            got = {"chain": chain_of(figure), "selection": selection_of(figure), "panel_h": figure.layout.panel_h}
            want = {key: g[key] for key in got}
            if got != want:
                found.append({"set": replay_set["name"], "gesture": g["name"], "points": g["points"], "tool": want,
                              "canvas": got})
    finally:
        figure.close()
    return found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Replay the real tool's gestures on the real canvas.")
    parser.add_argument("--out", required=True, help="where pointer_replay.json goes, outside the repo")
    args = parser.parse_args(argv)
    from raman.app.zoom_eval import rig
    rig.start_app(platform="offscreen", scale=1, run_dir=os.path.join(args.out, "run"))
    sets = load()
    found = [d for replay_set in sets for d in differences(replay_set)]
    os.makedirs(args.out, exist_ok=True)
    path = os.path.join(args.out, "pointer_replay.json")
    with open(path, "w", encoding="ascii") as fh:
        json.dump({"gestures": sum(len(s["gestures"]) for s in sets), "differed": found}, fh, indent=1)
    rig._say(f"{sum(len(s['gestures']) for s in sets)} gestures, {len(found)} differed. {path}")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
