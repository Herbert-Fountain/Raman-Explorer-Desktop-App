"""experiment_panel.py — the Experiment tab: a 24-well plate + a cascade metadata inspector +
acquisition status, reading the in-memory ``Experiment`` container (``session/experiment.py``).

This is app-layer but deliberately **Qt-only** — no napari, no ``session_io``, no window objects — so it
is constructible **headless with FAKE injected deps**: a ``get_experiment`` callable (read the container
fresh on every refresh), an ``on_open_well`` callback (the plate "Open" action), and a status colour
palette. It follows the ``_AskPanel`` class-wrap convention: keyword-only deps stored on ``self``,
``self.root = None``, the widget tree assembled in ``_build`` which ends by setting ``self.root``.

The plate colours each well by its **status** through a purpose-built STATUS palette (empty / configured
/ acquired), NOT the injected cluster palette — status is a categorical meaning, so it gets its own
legend'd colours (spec §7). The ``cluster_palette`` parameter is still accepted for API stability but no
longer drives the well colours. A compact legend under the plate documents the three status colours. The
Open button drives ``swap_active`` via the injected ``on_open_well``; because ``swap_active`` RAISES for a
well with no ``bundle_path``, the button is disabled (and the open path guarded) for any non-acquired well.

Load-bearing class names: the a11y GUI-tree golden keys on the widget class ``__name__`` — keep
``_ExperimentPanel`` and ``_PlateWidget`` exactly.
"""
from __future__ import annotations

import os

from qtpy.QtCore import QPoint, QPointF, QRectF, Qt
from qtpy.QtGui import QColor, QPainter, QPainterPath, QPen
from qtpy.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from raman.core.app_logging import get_logger as _get_logger
from raman.session.experiment import PLATE_ROWS, plate_well_ids, well_status

_logger = _get_logger("experiment")

# Purpose-built STATUS palette (do NOT reuse the injected cluster palette for status meaning): the three
# statuses well_status() derives get their own legend'd colours. empty -> a low-saturation light grey
# that reads as a hollow/unfilled well; configured -> amber; acquired -> green. The legend row under the
# plate documents these (spec §7).
_STATUS_COLORS = {
    "empty": (216, 216, 212, 255),        # light, low-saturation grey — the "hollow" look
    "configured": (240, 173, 45, 255),    # amber
    "acquired": (46, 170, 100, 255),      # green
}
_STATUS_FALLBACK = (150, 150, 150, 255)
# Legend order (maturity order) + the human labels shown beside each swatch.
_STATUS_LEGEND = (("empty", "Empty"), ("configured", "Configured"), ("acquired", "Acquired"))

# Primary-action styling for the Open button when it is enabled (an acquired well is selected). Cleared
# to "" when disabled so the button falls back to the platform's greyed look + the helper text.
_PRIMARY_BTN_QSS = (
    "QPushButton {"
    " background-color: #2f7d4f; color: white; font-weight: bold;"
    " border: none; border-radius: 4px; padding: 6px 14px; }"
    "QPushButton:hover { background-color: #35915b; }"
)


def _status_color(status):
    """RGBA tuple for a well STATUS from the purpose-built status palette (empty/configured/acquired),
    NOT the injected cluster palette. Falls back to a neutral grey for an unknown status."""
    return _STATUS_COLORS.get(status, _STATUS_FALLBACK)


def _pretty(key: str) -> str:
    """A raw metadata key -> a spelled-out, capitalized label (project UI style). 'cell_type' -> 'Cell
    type'."""
    return str(key).replace("_", " ").strip().capitalize() or str(key)


class _PlateWidget(QWidget):
    """A custom-painted 24-well microplate (6 cols x 4 rows, A1..D6), drawn to *read as a real plate*.

    This is a plain ``QWidget`` with a ``paintEvent`` (no pyqtgraph): a rounded off-white plastic **body**
    with a **chamfered A1 corner** (the top-left orientation notch of a real microplate), muted **row
    (A-D) / column (1-6) labels** in the margins, and a 6x4 grid of **recessed wells** — each a depression
    (darker rim + inner shadow) whose base is filled by the well's STATUS colour (empty / configured /
    acquired) from the purpose-built status palette, NOT the injected cluster palette. A small dark well-id
    label is centred in each well for legibility.

    The **selected** well gets a high-contrast dark ring; **hover** gets a subtle blue ring (mouse tracking
    on, so it updates as the pointer moves) — the two are visually distinct. Colours are read LIVE from the
    injected ``status_of`` on every paint, so an upstream status change is reflected by ``refresh()`` (a
    repaint). Hit-testing (``_well_at`` / ``_well_center``) maps a click x,y to the well circle that
    contains it: a single click selects (fires ``on_select``); a double-click opens (fires ``on_open``).
    The widget keeps a ~3:2 microplate aspect (a centred body inside its rect) so it never looks stretched.
    """

    # --- plate chrome colours (flat-modern, not skeuomorphic-glossy) --------
    _BODY_FILL = QColor(236, 236, 234)         # ~#ECECEA off-white plastic frame
    _BODY_BORDER = QColor(178, 178, 174)       # subtle darker border
    _BODY_BEVEL = QColor(255, 255, 255, 160)   # faint inner highlight bevel
    _LABEL_COLOR = QColor(120, 120, 120)       # muted row/col headers
    _WELL_RIM = QColor(150, 150, 147)          # depression rim / drop shadow under the well
    _WELL_INNER_SHADOW = QColor(0, 0, 0, 55)   # inner-shadow ring -> the "recessed" cue
    _WELL_ID_COLOR = QColor(45, 45, 50)        # small centred well-id label
    _SELECT_RING = QColor(22, 22, 27)          # selected: thick high-contrast dark ring
    _HOVER_RING = QColor(90, 160, 224)         # hover: subtle blue ring (distinct from selection)

    _ASPECT = 3.0 / 2.0                        # a microplate is wider than tall

    def __init__(self, *, well_ids, status_of, cluster_palette, on_select, on_open=None, parent=None):
        super().__init__(parent)
        self.well_ids = list(well_ids)
        self._status_of = status_of
        # Accepted for API stability only — status colours come from the purpose-built status palette.
        self._palette = list(cluster_palette or [])
        self._on_select = on_select
        self._on_open = on_open
        self._selected = None
        self._hovered = None

        # Hover highlight needs move events even with no button pressed.
        self.setMouseTracking(True)
        # ~3:2 microplate; kept in the ~360-560 wide band (as before).
        self.setMinimumSize(360, 240)
        self.setMaximumSize(540, 360)

        # (row, col) index per well id — row A at the top, col 1 at the left.
        self._rc = {}
        for wid in self.well_ids:
            r = PLATE_ROWS.index(wid[0])
            c = int(wid[1:]) - 1
            self._rc[wid] = (r, c)

    # --- geometry -----------------------------------------------------------
    def _plate_rect(self) -> QRectF:
        """The plate BODY rectangle: a ~3:2 rect centred inside the widget (with a small margin) so the
        plate keeps its aspect and never stretches when the widget is a different shape."""
        w = float(self.width())
        h = float(self.height())
        m = 6.0
        avail_w = max(1.0, w - 2 * m)
        avail_h = max(1.0, h - 2 * m)
        if avail_w / avail_h > self._ASPECT:
            body_h = avail_h
            body_w = body_h * self._ASPECT
        else:
            body_w = avail_w
            body_h = body_w / self._ASPECT
        x = (w - body_w) / 2.0
        y = (h - body_h) / 2.0
        return QRectF(x, y, body_w, body_h)

    def _layout(self):
        """Derive the drawing metrics from the current body rect. Returns
        ``(body, notch, grid_left, grid_top, cell_w, cell_h, radius)`` — shared by ``paintEvent`` and the
        hit-testing helpers so the picture and the click map always agree."""
        body = self._plate_rect()
        notch = min(body.width(), body.height()) * 0.09     # A1 chamfer size
        pad = body.width() * 0.028                          # body inner padding
        gutter_left = body.width() * 0.055                  # room for row labels
        gutter_top = body.height() * 0.09                   # room for column labels
        grid_left = body.left() + pad + gutter_left
        grid_top = body.top() + pad + gutter_top
        grid_right = body.right() - pad
        grid_bottom = body.bottom() - pad
        cell_w = (grid_right - grid_left) / 6.0
        cell_h = (grid_bottom - grid_top) / 4.0
        radius = min(cell_w, cell_h) * 0.5 * 0.80           # 80% of the smaller cell half-extent
        return body, notch, grid_left, grid_top, cell_w, cell_h, radius

    def _center_xy(self, well_id, grid_left, grid_top, cell_w, cell_h):
        r, c = self._rc[well_id]
        return grid_left + (c + 0.5) * cell_w, grid_top + (r + 0.5) * cell_h

    def _well_center(self, well_id) -> QPoint:
        """The centre pixel of a well's circle (widget coordinates) — the point a click must land on. A
        small read-only surface for tests (feed it to a simulated click / to ``_well_at``)."""
        _b, _n, gl, gt, cw, ch, _r = self._layout()
        cx, cy = self._center_xy(well_id, gl, gt, cw, ch)
        return QPoint(round(cx), round(cy))

    def _well_at(self, pos):
        """The ``well_id`` whose circle contains ``pos`` (a QPoint/QPointF in widget coordinates), or
        ``None``. This IS the click hit-test: which well circle did the pointer fall inside."""
        _b, _n, gl, gt, cw, ch, radius = self._layout()
        px = float(pos.x())
        py = float(pos.y())
        hit_r2 = (radius * 1.05) ** 2                        # a touch of forgiveness around the rim
        for wid in self.well_ids:
            cx, cy = self._center_xy(wid, gl, gt, cw, ch)
            if (px - cx) ** 2 + (py - cy) ** 2 <= hit_r2:
                return wid
        return None

    # --- selection ----------------------------------------------------------
    @property
    def selected(self):
        return self._selected

    def color_for(self, well_id):
        """The status RGBA a well is painted with — reads the LIVE status, so e.g. an empty well and an
        acquired well return different colours. A small read-only surface for tests/diagnostics."""
        return _status_color(self._status_of(well_id))

    def select(self, well_id):
        """Programmatic + click-driven selection: highlight the well and notify via ``on_select``."""
        if well_id not in self._rc:
            return
        self._selected = well_id
        self.update()
        if self._on_select is not None:
            self._on_select(well_id)

    def refresh(self):
        """Re-read status + repaint. Status is pulled live from ``status_of`` inside ``paintEvent``, so a
        repaint is all that is needed to reflect an upstream status change."""
        self.update()

    # --- painting -----------------------------------------------------------
    @staticmethod
    def _body_path(rect: QRectF, notch: float) -> QPainterPath:
        """A rounded-rectangle plate body whose TOP-LEFT corner is a diagonal chamfer of size ``notch``
        (the A1 orientation cut of a real microplate)."""
        left, top, right, bottom = rect.left(), rect.top(), rect.right(), rect.bottom()
        cr = min(rect.width(), rect.height()) * 0.045       # gentle rounding on the other corners
        path = QPainterPath()
        path.moveTo(left + notch, top)                       # start just past the A1 chamfer
        path.lineTo(right - cr, top)
        path.quadTo(right, top, right, top + cr)             # top-right
        path.lineTo(right, bottom - cr)
        path.quadTo(right, bottom, right - cr, bottom)       # bottom-right
        path.lineTo(left + cr, bottom)
        path.quadTo(left, bottom, left, bottom - cr)         # bottom-left
        path.lineTo(left, top + notch)
        path.lineTo(left + notch, top)                       # the diagonal A1 chamfer
        path.closeSubpath()
        return path

    def paintEvent(self, _ev):
        body, notch, gl, gt, cw, ch, radius = self._layout()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)

        # Plate body: off-white fill + subtle darker border, with the chamfered A1 corner.
        p.setPen(QPen(self._BODY_BORDER, 1.5))
        p.setBrush(self._BODY_FILL)
        p.drawPath(self._body_path(body, notch))

        # Faint inner bevel: a lighter stroke just inside the body edge (a thin plastic lip).
        inner = body.adjusted(3.0, 3.0, -3.0, -3.0)
        p.setPen(QPen(self._BODY_BEVEL, 1.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(self._body_path(inner, notch * 0.82))

        # Muted row (A-D, left gutter) + column (1-6, top gutter) labels.
        p.setPen(self._LABEL_COLOR)
        font = p.font()
        font.setPointSizeF(max(6.0, radius * 0.52))
        p.setFont(font)
        for c in range(6):
            cx = gl + (c + 0.5) * cw
            p.drawText(QRectF(cx - cw / 2.0, body.top(), cw, gt - body.top()),
                       int(Qt.AlignHCenter | Qt.AlignVCenter), str(c + 1))
        for r in range(4):
            cy = gt + (r + 0.5) * ch
            p.drawText(QRectF(body.left(), cy - ch / 2.0, gl - body.left(), ch),
                       int(Qt.AlignHCenter | Qt.AlignVCenter), PLATE_ROWS[r])

        # Wells.
        for wid in self.well_ids:
            cx, cy = self._center_xy(wid, gl, gt, cw, ch)
            self._paint_well(p, wid, cx, cy, radius)

        p.end()

    def _paint_well(self, p: QPainter, wid, cx: float, cy: float, radius: float):
        """One recessed well: a darker rim/shadow, a status-coloured base, an inner-shadow ring for depth,
        then the selection/hover ring and a centred id label."""
        center = QPointF(cx, cy)
        fill = QColor(*_status_color(self._status_of(wid)))

        # Depression rim / drop shadow: a slightly larger, darker disc under the base.
        p.setPen(Qt.NoPen)
        p.setBrush(self._WELL_RIM)
        p.drawEllipse(center, radius + 1.6, radius + 1.6)

        # Well base: the status colour, with a faintly darker outline.
        p.setBrush(fill)
        p.setPen(QPen(self._WELL_RIM.darker(118), 1.0))
        p.drawEllipse(center, radius, radius)

        # Inner-shadow ring just inside the rim -> reads as a recessed depression, not a flat dot.
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(self._WELL_INNER_SHADOW, max(1.5, radius * 0.12)))
        p.drawEllipse(center, radius - 1.5, radius - 1.5)

        # Selection (thick dark ring) and hover (subtle blue ring) — clearly distinct.
        if wid == self._selected:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(self._SELECT_RING, 3.0))
            p.drawEllipse(center, radius + 3.5, radius + 3.5)
        elif wid == self._hovered:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(self._HOVER_RING, 2.0))
            p.drawEllipse(center, radius + 2.5, radius + 2.5)

        # Centred well-id label — dark, so it stays legible on grey/amber/green alike.
        p.setPen(self._WELL_ID_COLOR)
        lab = p.font()
        lab.setPointSizeF(max(5.5, radius * 0.55))
        lab.setBold(False)
        p.setFont(lab)
        p.drawText(QRectF(cx - radius, cy - radius, 2 * radius, 2 * radius), int(Qt.AlignCenter), wid)

    # --- events -------------------------------------------------------------
    @staticmethod
    def _event_pos(ev):
        """Widget-local click point, tolerant across Qt bindings (Qt6 ``position()`` -> Qt5 ``pos()``)."""
        if hasattr(ev, "position"):
            pt = ev.position()
            return pt.toPoint() if hasattr(pt, "toPoint") else pt
        return ev.pos()

    def mousePressEvent(self, ev):
        wid = self._well_at(self._event_pos(ev))
        if wid is not None:
            self.select(wid)
        else:
            super().mousePressEvent(ev)

    def mouseDoubleClickEvent(self, ev):
        wid = self._well_at(self._event_pos(ev))
        if wid is not None:
            self.select(wid)
            if self._on_open is not None:
                self._on_open(wid)
        else:
            super().mouseDoubleClickEvent(ev)

    def mouseMoveEvent(self, ev):
        wid = self._well_at(self._event_pos(ev))
        if wid != self._hovered:
            self._hovered = wid
            self.update()
        super().mouseMoveEvent(ev)

    def leaveEvent(self, ev):
        if self._hovered is not None:
            self._hovered = None
            self.update()
        super().leaveEvent(ev)


class _ExperimentPanel:
    """The Experiment tab controller (class-wrap convention).

    Keyword-only deps in ``__init__`` are stored on ``self``; ``self.root`` starts ``None`` and is set at
    the end of ``_build``. Everything reads the container fresh through ``self._get_experiment()`` so the
    panel reflects the live plate without holding a stale copy.
    """

    def __init__(self, *, get_experiment, on_open_well, cluster_palette):
        self._get_experiment = get_experiment
        self._on_open_well = on_open_well
        self._cluster_palette = list(cluster_palette or [])
        self.root = None
        self._selected = None
        self._legend = None
        self._legend_entries = []
        self._build()

    # --- container reads / cascade resolution -------------------------------
    def _status_of(self, well_id):
        exp = self._get_experiment()
        h = exp.wells.get(well_id)
        return well_status(h) if h is not None else "empty"

    def _cascade_fields(self, well_id):
        """Ordered ``[(label, value, source)]`` for the selected well: identity rows (no source tag) then
        the cascade-resolved metadata, where a well-level field overrides a plate default. ``source`` is
        empty for the identity/bundle rows and ``"well"`` / ``"plate default"`` for metadata."""
        exp = self._get_experiment()
        h = exp.wells.get(well_id)
        rows = [("Well", well_id, ""), ("Status", self._status_of(well_id), "")]
        plate_defaults = dict(getattr(exp, "plate_meta", {}) or {})
        well_meta = dict(h.metadata) if (h is not None and h.metadata) else {}
        for key in sorted(set(well_meta) | set(plate_defaults)):
            if key in well_meta:
                rows.append((_pretty(key), well_meta[key], "well"))
            else:
                rows.append((_pretty(key), plate_defaults[key], "plate default"))
        if h is not None and h.bundle_path:
            rows.append(("Bundle", h.bundle_path, ""))
        return rows

    # --- build --------------------------------------------------------------
    def _build_legend(self):
        """A compact legend row: a small colour swatch + label for each status (Empty/Configured/
        Acquired), so the plate's status colours are self-documenting (spec §7)."""
        box = QWidget()
        lay = QHBoxLayout(box)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self._legend_entries = []
        for status, text in _STATUS_LEGEND:
            r, g, b, _a = _status_color(status)
            swatch = QLabel()
            swatch.setFixedSize(12, 12)
            swatch.setStyleSheet(
                f"background-color: rgb({r},{g},{b}); border: 1px solid #7a7a7a; border-radius: 2px;")
            lbl = QLabel(text)
            lay.addWidget(swatch)
            lay.addWidget(lbl)
            lay.addSpacing(10)
            self._legend_entries.append((text, (r, g, b, _a)))
        lay.addStretch(1)
        return box

    def _build(self):
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(12, 12, 12, 12)

        # Constrain the content column to a sensible width and centre it (stretch on both sides) so it
        # stops hugging the top-left; the trailing vertical stretch anchors the block to the top.
        row = QHBoxLayout()
        row.addStretch(1)

        grp = QGroupBox("Experiment")
        grp.setMaximumWidth(560)
        grp_lay = QVBoxLayout(grp)
        grp_lay.setSpacing(8)              # tighten the vertical voids between title/progress/plate

        self._progress_lbl = QLabel()
        self._progress_lbl.setStyleSheet("font-weight: bold;")
        grp_lay.addWidget(self._progress_lbl)

        self._plate = _PlateWidget(
            well_ids=plate_well_ids(),
            status_of=self._status_of,
            cluster_palette=self._cluster_palette,
            on_select=self._on_well_selected,
            on_open=self._maybe_open,
        )
        grp_lay.addWidget(self._plate)

        self._legend = self._build_legend()
        grp_lay.addWidget(self._legend)

        insp_box = QGroupBox("Selected Well")
        self._inspector_form = QFormLayout(insp_box)
        grp_lay.addWidget(insp_box)

        self._open_btn = QPushButton("Open in Targeting →")
        self._open_btn.setEnabled(False)
        self._open_btn.clicked.connect(self._on_open_clicked)
        grp_lay.addWidget(self._open_btn)

        row.addWidget(grp)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)

        self._refresh_progress()

        # Initial selection: the active well if set, else the first present well, else none.
        exp = self._get_experiment()
        initial = exp.active_well_id or next(iter(exp.wells), None)
        if initial is not None:
            self._plate.select(initial)
        else:
            self._render_inspector(None)
            self._update_open_button(None)

        self.root = w

    # --- selection wiring ---------------------------------------------------
    def _on_well_selected(self, well_id):
        self._selected = well_id
        self._render_inspector(well_id)
        self._update_open_button(well_id)

    def _update_open_button(self, well_id):
        exp = self._get_experiment()
        h = exp.wells.get(well_id) if well_id else None
        has_bundle = bool(h is not None and h.bundle_path)   # swap_active raises without a bundle
        self._open_btn.setEnabled(has_bundle)
        if has_bundle:
            # Primary action: accent background + bold, with the well id in the label.
            self._open_btn.setText(f"Open {well_id} in Targeting →")
            self._open_btn.setStyleSheet(_PRIMARY_BTN_QSS)
        else:
            # Disabled: say WHY it is greyed rather than leaving a dead "Open" button.
            self._open_btn.setText("Select an acquired well to open")
            self._open_btn.setStyleSheet("")

    def _render_inspector(self, well_id):
        while self._inspector_form.rowCount():
            self._inspector_form.removeRow(0)
        if not well_id:
            self._inspector_form.addRow(QLabel("No well selected."))
            return
        for label, value, source in self._cascade_fields(well_id):
            if label == "Bundle":
                # A bundle path is a long absolute path — show just the filename, full path on hover.
                fld = QLabel(os.path.basename(str(value)))
                fld.setToolTip(str(value))
            else:
                text = f"{value} · {source}" if source else f"{value}"
                fld = QLabel(text)
            self._inspector_form.addRow(f"{label}:", fld)

    def _refresh_progress(self):
        exp = self._get_experiment()
        total = len(plate_well_ids())     # always 24 (a 24-well plate)
        acquired = sum(1 for h in exp.wells.values() if well_status(h) == "acquired")
        self._progress_lbl.setText(f"Acquired {acquired} of {total}")

    # --- open ---------------------------------------------------------------
    def _on_open_clicked(self):
        if self._selected is not None:
            self._maybe_open(self._selected)

    def _maybe_open(self, well_id):
        """Guarded open: only acquired wells (with a bundle) reach ``on_open_well`` — ``swap_active``
        would raise otherwise. Guards the double-click path too, not just the (disabled) button."""
        exp = self._get_experiment()
        h = exp.wells.get(well_id)
        if h is None or not h.bundle_path:
            _logger.debug("open ignored for non-acquired well %s", well_id)
            return
        self._on_open_well(well_id)

    # --- inspection surface (tests / diagnostics) ---------------------------
    def legend_entries(self):
        """``[(label, rgba), ...]`` for the status legend swatches — a small read-only surface for tests
        and diagnostics (does not affect the widget tree)."""
        return list(self._legend_entries)

    def inspector_snapshot(self):
        """``{label_text: field_text}`` for the current inspector rows — a small read-only surface for
        tests and diagnostics (does not affect the widget tree)."""
        out = {}
        for i in range(self._inspector_form.rowCount()):
            lbl_item = self._inspector_form.itemAt(i, QFormLayout.LabelRole)
            fld_item = self._inspector_form.itemAt(i, QFormLayout.FieldRole)
            key = (lbl_item.widget().text() if lbl_item and lbl_item.widget() else str(i))
            val = (fld_item.widget().text() if fld_item and fld_item.widget() else "")
            out[key] = val
        return out


def build_experiment_widget(*, get_experiment, on_open_well, cluster_palette) -> QWidget:
    """Thin factory (panel class-wrap): build the controller and return its assembled ``.root`` widget,
    so the ``main()`` mode wiring (Task 3) stays a one-liner."""
    return _ExperimentPanel(
        get_experiment=get_experiment,
        on_open_well=on_open_well,
        cluster_palette=cluster_palette,
    ).root
