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

import pyqtgraph as pg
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


class _PlateWidget(pg.PlotWidget):
    """A 24-well (6 cols x 4 rows, A1..D6) clickable plate.

    Wells are large scatter spots laid out row-major with row A at the top (``y = -row_index``, normal
    axis so the id text stays upright); each spot's ``data`` is its ``well_id`` and its ``brush`` is the
    STATUS colour (from the purpose-built status palette, not the injected cluster palette). Clicking a
    spot selects it (fires ``on_select``); double-clicking opens the selected well (fires ``on_open``).
    Colours refresh from the injected ``status_of`` callable so a status change upstream is reflected by
    a ``refresh()``. The plate background is transparent so it blends into the tab (no pasted-in white box).
    """

    def __init__(self, *, well_ids, status_of, cluster_palette, on_select, on_open=None, parent=None):
        super().__init__(parent)
        self.well_ids = list(well_ids)
        self._status_of = status_of
        # Accepted for API stability only — status colours come from the purpose-built status palette.
        self._palette = list(cluster_palette or [])
        self._on_select = on_select
        self._on_open = on_open
        self._selected = None

        # Transparent background so the plate blends into the app's tab instead of a white box.
        self.setBackground(None)

        plot = self.getPlotItem()
        plot.setMenuEnabled(False)
        plot.hideAxis("left")
        plot.hideAxis("bottom")
        plot.setMouseEnabled(x=False, y=False)
        self.setMinimumSize(360, 260)
        self.setMaximumSize(560, 380)

        # Row-major positions: x = col index (0..5), y = -row index (0..-3) so A sits at the top.
        self._pos = {}
        for wid in self.well_ids:
            r = PLATE_ROWS.index(wid[0])
            c = int(wid[1:]) - 1
            self._pos[wid] = (float(c), float(-r))

        self._scatter = pg.ScatterPlotItem(size=34, hoverable=True,
                                           hoverPen=pg.mkPen("cyan", width=2))
        self._scatter.sigClicked.connect(self._on_spot_clicked)
        plot.addItem(self._scatter)

        # Well-id text labels for readability (purely cosmetic — no effect on selection/tests). Dark text
        # so the id stays legible on the light "empty" swatch as well as the amber/green filled ones.
        self._labels = []
        for wid, (x, y) in self._pos.items():
            t = pg.TextItem(wid, color=(30, 30, 30), anchor=(0.5, 0.5))
            t.setPos(x, y)
            plot.addItem(t)
            self._labels.append(t)

        plot.setXRange(-0.5, 5.5, padding=0)
        plot.setYRange(-3.5, 0.5, padding=0)
        self.refresh()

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
        if well_id not in self._pos:
            return
        self._selected = well_id
        self.refresh()
        if self._on_select is not None:
            self._on_select(well_id)

    def refresh(self):
        """(Re)build the spot brushes/pens from the current per-well status + the selection.

        The SELECTED well gets a thick, high-contrast dark ring (clearly distinct from the cyan HOVER
        pen), plus a size bump, so the selection reads even on a light "empty" well."""
        spots = []
        for wid in self.well_ids:
            x, y = self._pos[wid]
            status = self._status_of(wid)
            is_sel = (wid == self._selected)
            spots.append({
                "pos": (x, y),
                "data": wid,
                "brush": pg.mkBrush(_status_color(status)),
                # Selected: thick near-black ring (NOT the cyan hover colour). Unselected: thin light grey.
                "pen": (pg.mkPen((20, 20, 25), width=4) if is_sel else pg.mkPen((120, 120, 120), width=1)),
                "size": (42 if is_sel else 34),
            })
        self._scatter.setData(spots)

    # --- events -------------------------------------------------------------
    def _on_spot_clicked(self, _item, points):
        if not len(points):
            return
        self.select(str(points[0].data()))

    def mouseDoubleClickEvent(self, ev):
        super().mouseDoubleClickEvent(ev)
        if self._selected is not None and self._on_open is not None:
            self._on_open(self._selected)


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
