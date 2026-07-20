"""experiment_panel.py — the Experiment tab: a 24-well plate + a cascade metadata inspector +
acquisition status, reading the in-memory ``Experiment`` container (``session/experiment.py``).

This is app-layer but deliberately **Qt-only** — no napari, no ``session_io``, no window objects — so it
is constructible **headless with FAKE injected deps**: a ``get_experiment`` callable (read the container
fresh on every refresh), an ``on_open_well`` callback (the plate "Open" action), and a status colour
palette. It follows the ``_AskPanel`` class-wrap convention: keyword-only deps stored on ``self``,
``self.root = None``, the widget tree assembled in ``_build`` which ends by setting ``self.root``.

The plate colours each well by its **status** (empty / configured / acquired) through the injected
palette (a list of RGBA tuples) via a small **local** rank-index helper — deliberately NOT importing
``explore_window``'s palette machinery (that module is owned by a parallel session). The Open button
drives ``swap_active`` via the injected ``on_open_well``; because ``swap_active`` RAISES for a well with
no ``bundle_path``, the button is disabled (and the open path guarded) for any non-acquired well.

Load-bearing class names: the a11y GUI-tree golden keys on the widget class ``__name__`` — keep
``_ExperimentPanel`` and ``_PlateWidget`` exactly.
"""
from __future__ import annotations

import pyqtgraph as pg
from qtpy.QtWidgets import (
    QFormLayout,
    QGroupBox,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from raman.core.app_logging import get_logger as _get_logger
from raman.session.experiment import PLATE_ROWS, plate_well_ids, well_status

_logger = _get_logger("experiment")

# Status -> palette rank. Mirrors embedding_scatter's `palette[idx % len(palette)]` rank-index pattern
# LOCALLY (do NOT import explore_window). The three statuses well_status() derives, in maturity order.
_STATUS_RANK = {"empty": 0, "configured": 1, "acquired": 2}


def _status_rgba(status, palette):
    """RGBA tuple for a well status via the injected palette, using the rank-index pattern
    (``palette[idx % len(palette)]``). Falls back to a neutral grey if no palette was injected."""
    if not palette:
        return (150, 150, 150, 255)
    idx = _STATUS_RANK.get(status, 0)
    return tuple(palette[idx % len(palette)])


def _pretty(key: str) -> str:
    """A raw metadata key -> a spelled-out, capitalized label (project UI style). 'cell_type' -> 'Cell
    type'."""
    return str(key).replace("_", " ").strip().capitalize() or str(key)


class _PlateWidget(pg.PlotWidget):
    """A 24-well (6 cols x 4 rows, A1..D6) clickable plate.

    Wells are large scatter spots laid out row-major with row A at the top (``y = -row_index``, normal
    axis so the id text stays upright); each spot's ``data`` is its ``well_id`` and its ``brush`` is the
    status colour. Clicking a spot selects it (fires ``on_select``); double-clicking opens the selected
    well (fires ``on_open``). Colours refresh from the injected ``status_of`` callable so a status change
    upstream is reflected by a ``refresh()``.
    """

    def __init__(self, *, well_ids, status_of, cluster_palette, on_select, on_open=None, parent=None):
        super().__init__(parent)
        self.well_ids = list(well_ids)
        self._status_of = status_of
        self._palette = list(cluster_palette or [])
        self._on_select = on_select
        self._on_open = on_open
        self._selected = None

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

        # Well-id text labels for readability (purely cosmetic — no effect on selection/tests).
        self._labels = []
        for wid, (x, y) in self._pos.items():
            t = pg.TextItem(wid, color=(235, 235, 235), anchor=(0.5, 0.5))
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

    def select(self, well_id):
        """Programmatic + click-driven selection: highlight the well and notify via ``on_select``."""
        if well_id not in self._pos:
            return
        self._selected = well_id
        self.refresh()
        if self._on_select is not None:
            self._on_select(well_id)

    def refresh(self):
        """(Re)build the spot brushes/pens from the current per-well status + the selection."""
        spots = []
        for wid in self.well_ids:
            x, y = self._pos[wid]
            status = self._status_of(wid)
            is_sel = (wid == self._selected)
            spots.append({
                "pos": (x, y),
                "data": wid,
                "brush": pg.mkBrush(_status_rgba(status, self._palette)),
                "pen": (pg.mkPen("cyan", width=3) if is_sel else pg.mkPen((60, 60, 60))),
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
    def _build(self):
        w = QWidget()
        lay = QVBoxLayout(w)

        grp = QGroupBox("Experiment")
        grp_lay = QVBoxLayout(grp)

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

        insp_box = QGroupBox("Selected well")
        self._inspector_form = QFormLayout(insp_box)
        grp_lay.addWidget(insp_box)

        self._open_btn = QPushButton("Open in Targeting →")
        self._open_btn.setEnabled(False)
        self._open_btn.clicked.connect(self._on_open_clicked)
        grp_lay.addWidget(self._open_btn)

        lay.addWidget(grp)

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
        self._open_btn.setText(
            f"Open {well_id} in Targeting →" if well_id else "Open in Targeting →")

    def _render_inspector(self, well_id):
        while self._inspector_form.rowCount():
            self._inspector_form.removeRow(0)
        if not well_id:
            self._inspector_form.addRow(QLabel("No well selected."))
            return
        for label, value, source in self._cascade_fields(well_id):
            text = f"{value} · {source}" if source else f"{value}"
            self._inspector_form.addRow(f"{label}:", QLabel(text))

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
