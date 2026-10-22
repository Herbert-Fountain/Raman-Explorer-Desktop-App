"""targeting_common.py — shared preamble for the TargetingWindow subsystem modules.

Holds the module-level imports, the small pure helper functions, and the colour/threshold constants that
`targeting_window.py` (the `TargetingWindow` core) and every targeting mixin
(`targeting_{segmentation,acquisition,registration,gating,display,session}.py`) draw on. Split out from
`targeting_window.py` in the E14 god-class decomposition so the mixins import from here rather than from
`targeting_window` (which imports THEM for its bases), keeping the dependency graph acyclic:
`targeting_common <- mixins <- targeting_window`.
"""
from __future__ import annotations

from raman.targeting import targeting_geometry as _tgeo
from raman.core.app_logging import get_logger as _get_logger
from raman.core.rgba_overlay import FL_COLORS as _FL_COLORS_FROM_CORE

# Module-level logger. NOT named `_log`: open() defines a GUI-status closure `_log(msg, color=)`
# that would shadow it inside the builder, so the loud swallow sites use `_logger`
# (raman.targeting) - the Qt-free app-logging sink, safe from any closure or worker thread.
_logger = _get_logger("targeting")

# Target-dot on-screen sizing (read by _update_dot_sizes): the preferred screen diameter, and a cap
# at a fraction of the average cell so dots never balloon into blobs covering multiple cells.
_DOT_TARGET_SCREEN_PX = 9.0
_DOT_CELL_FRACTION_CAP = 0.5

# Overlay colours shared by the layer-display + exclusion overlays (Phase-B constant lift out of open()).
_EXCL_PURPLE = (170, 40, 220)     # user-excluded cells
_REGION_GREY = (150, 150, 150)    # region-of-interest outlines
# Cells measured in an EARLIER acquisition round: frozen out of every later round (re-hitting one
# records laser dose, not storage time). A distinct STEEL BLUE, not _REGION_GREY — these are not
# excluded artifacts, they are this coverslip's completed work, and conflating the two would hide
# whether a round has candidates left.
_MEASURED_ROUND_STEEL = (70, 130, 180)
# FL overlay colour map (name -> RGB); the LUT ramps alpha with intensity. Pure constant.
# The table itself now lives in raman.core.rgba_overlay beside the LUT builder that reads it, so a
# module outside the Targeting layer can draw a fluorescence channel in the same colour (imports point
# DOWN the layer order). This name is an ALIAS bound to that same object — not a copy — so the canvas
# and the exported figure cannot drift apart.
_FL_COLORS = _FL_COLORS_FROM_CORE

# Default Display opacity, in percent, per image key ("bf" or "fl<cid>"): the bright field draws
# opaque and each fluorescence color at 70 % over it (the old single slider's default). Display only.
_BF_DEFAULT_OPACITY = 100
_FL_DEFAULT_OPACITY = 70


def default_opacity(which) -> int:
    """The Display Opacity default, in percent, for image ``which`` ("bf" or "fl<cid>")."""
    return _BF_DEFAULT_OPACITY if which == "bf" else _FL_DEFAULT_OPACITY


# Schema version STAMPED into every session we write (v3 added the FL image + display settings; v4,
# 2026-09-14, stores fluorescence PER COLOR — "fluorescence_channels", one member per color).
# Its reader-side counterpart is ``session_io._KNOWN_SCHEMA_VERSION`` (which also decides whether a
# bundle is read as v4 or migrated from v3), and ``slide_bundle._SCHEMA_VERSION`` stamps slide-cut
# wells. A save that writes a REFERENCE to its experiment's kept capture instead of embedding the image
# is stamped ``shared_capture.REFERENCE_SCHEMA_VERSION`` (5) instead, and the reader knows that far;
# every embedding save stays 4 — pinned by test_session_fl_v4.py.
_SESSION_SCHEMA_VERSION = 4

# --- Phase-B decomposition: pure leaf helpers lifted out of ``open()`` --------------------
# These seven were proven self-contained by ``symtable`` (zero free variables — they read
# nothing from ``open()``'s 7k-line scope, only their arguments + module globals), so they move
# to module scope with no behaviour change: the closures inside ``open()`` still resolve them as
# module globals exactly as before. Lifting them shrinks the god-method and makes the genuinely
# testable ones (``_lm_num`` the messy-paste parser, ``_band_of_index``) unit-testable in
# isolation without a Qt environment. See ``test_targeting_window_helpers.py``.

def _acq_fit_table(t):
    # Uniform row height; use sizeHintForRow as a fallback because rowHeight
    # can be 0 before the table is first laid out/shown.
    _rows = t.rowCount()
    _rh = t.rowHeight(0) or t.sizeHintForRow(0) or 24
    t.setFixedHeight(t.horizontalHeader().height()
                     + _rows * _rh + 2 * t.frameWidth() + 2)


# Dashes that a copy-paste can substitute for an ASCII hyphen-minus. U+2212 MINUS SIGN is what most
# UIs, PDFs and spreadsheets emit for a negative number, and the old regex simply did not match it —
# so a pasted stage coordinate of −636.1 µm silently parsed as +636.1 and moved that landmark by
# 1,272 µm. Normalized before any matching.
_LM_DASHES = str.maketrans({"−": "-", "–": "-", "—": "-", "‐": "-", "‑": "-"})


def _lm_num(text):
    """Extract a numeric value from possibly-messy field/clipboard text (stray space/newline, or a
    label like ``'P6 13.78'``). Prefers a decimal token, else an integer. Returns None if there is no
    number **or if the text is ambiguous**. Shared by the stage X/Y and focus Z fields so a paste with
    stray characters still parses (a QDoubleValidator would reject the whole paste).

    These are STAGE COORDINATES in micrometres: they are fed to the pixel↔stage similarity fit, and
    every acquisition target this app writes is a bright-field pixel pushed through that transform. A
    mis-parse here does not look like corruption — it moves measured spots by a plausible amount. So
    this function refuses to guess. Where the old implementation silently returned the first integer
    run, it now returns None, and the caller (`_lm_stage_from_fields`) drops the landmark rather than
    fitting a wrong one. A missing landmark is visible; a wrong one is not.

    Refused as ambiguous (all of these previously returned a silently wrong number):

    ==============  =========  ==========================================================
    input           was        now
    ==============  =========  ==========================================================
    ``'8280,9'``    8280.0     None — decimal comma; 0.9 µm lost
    ``'1,234.5'``   234.5      None — digit-grouping comma; off by 1000 µm
    ``'8,280'``     8.0        None — grouping comma
    ``'3.2e3'``     3.2        None — scientific notation; off by 1000×
    ``'1.2.3'``     1.2        None — not a single number
    ``'−636.1'``    636.1      **-636.1** — U+2212 minus is now honoured, not dropped
    ==============  =========  ==========================================================

    Still parsed, unchanged: ``'13.78'``, ``'  13.78  '``, ``'P6 13.78'``, ``'x -3.5 y'``, ``'42'``,
    ``'-5'``, ``'+7'``, ``'5 then 3.14'`` (a decimal anywhere beats an earlier bare integer).
    """
    import re as _re_n
    t = (text or "").strip().translate(_LM_DASHES)
    if not t:
        return None
    for _pat in (r"[-+]?\d+\.\d+", r"[-+]?\d+"):
        m = _re_n.search(_pat, t)
        if m is None:
            continue
        s, e = m.span()
        after = t[e:e + 1]
        before = t[s - 1:s] if s else ""
        # A separator sitting between digits means the token we matched is only PART of the number:
        # "8280,9", "1,234.5", "1.2.3". Guessing which half is meant would move a landmark.
        if after in (",", ".") and t[e + 1:e + 2].isdigit():
            return None
        if before in (",", ".") and s >= 2 and t[s - 2:s - 1].isdigit():
            return None
        # Scientific notation: stage coordinates never use it, and truncating "3.2e3" to 3.2 is a
        # 1000x error. Refuse rather than interpret.
        if after in ("e", "E") and _re_n.match(r"[-+]?\d", t[e + 1:e + 3]):
            return None
        return float(m.group(0))
    return None


def _band_of_index(plan, i):
    """Band.index that input target i was assigned to (None if dropped)."""
    for _b in plan.bands:
        if i in _b.target_indices:
            return _b.index
    return None


def _reveal_folder(path):
    """Open the folder containing `path` in the file manager (Windows)."""
    try:
        import os as _os_rf
        _d = _os_rf.path.dirname(str(path)) or "."
        if _os_rf.path.isdir(_d):
            _os_rf.startfile(_d)
    except Exception:
        _logger.debug("folder reveal in file manager failed", exc_info=True)


#: True under the test suite, the GUI flows and the golden capture (set in src/conftest.py, gui_flows.boot and
#: gui_capture.run_capture): no file-manager window opens there. Read at call time, so a test can turn it off.
REVEAL_DISABLED = False


def reveal_in_file_manager(path):
    """Open the file manager on ``path``'s folder with ``path`` itself selected, so the coordinate file just
    written for WITec is the one thing the operator's eye lands on (Herb, 2026-10-20). Returns the folder, or
    None when disabled or when the file manager could not be started (logged, never raised).

    Windows: ``explorer /select,"<file>"`` — the single-string form, the path attached to the comma, is the one
    that works; explorer returns non-zero even on success, so its exit code is not read. The ONE reveal: Explore's
    ``_reveal_path`` calls it too, so :data:`REVEAL_DISABLED` covers every export."""
    if REVEAL_DISABLED:
        return None
    import os
    import subprocess
    import sys
    try:
        p = os.path.abspath(str(path))
        folder = p if os.path.isdir(p) else os.path.dirname(p)
        if sys.platform.startswith("win"):
            if os.path.isfile(p):
                subprocess.Popen(f'explorer /select,"{os.path.normpath(p)}"')
            else:
                os.startfile(folder)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", p] if os.path.exists(p) else ["open", folder])
        else:
            subprocess.Popen(["xdg-open", folder])
        return folder
    except Exception:
        _logger.debug("revealing %s in the file manager failed", path, exc_info=True)
        return None


def _exclusions_log_path(state):
    """The open well's working copy of its exclusions audit trail, made empty for a well that has none yet.

    Held in the well's state (``exclusions_log_path``, cleared with the well by reset_well_state), in the
    session scratch — not the WITec output folder — and bundled into the well's session zip on save; a load
    installs the well's own. Until 2026-10-21 it was ONE file per process, reset only by a session load, so a
    never-saved well, an empty one, a new experiment or a Discard kept the previous well's rows and its save
    bundled them (Herb's passage-4 and passage-9 wells). For WRITING a row: a reader that must not create a
    file uses :func:`_exclusions_log_bytes`."""
    import os as _osx
    path = state.get("exclusions_log_path")
    if path and _osx.path.exists(path):
        return path
    from raman.session import session_io as _sio
    path = _sio.new_working_file("exclusions_log_", ".csv")
    state.update(exclusions_log_path=path)   # routed, not savable: making the file marks nothing unsaved
    return path


def _exclusions_log_bytes(state):
    """The open well's exclusions audit trail as it is now, or None when the well has none. Read when a save
    is gathered, on the main thread, so the save bundles exactly the rows written before it was pressed."""
    path = state.get("exclusions_log_path")
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return None


def _exclusion_log_user():
    try:
        import getpass as _gp
        return _gp.getuser()
    except Exception:
        return ""


def _exclusion_log_now():
    import datetime as _dtx
    try:                                    # timezone-aware, so events from
        return _dtx.datetime.now().astimezone().isoformat(timespec="seconds")
    except Exception:
        return _dtx.datetime.now().isoformat(timespec="seconds")


#: Points per Cell's upper limit with the older spread layout (the A–G rules allow 1–7: A … G).
SPREAD_MAX_POINTS_PER_CELL = 50
POINTS_PER_CELL_TOOLTIP_SPREAD = (
    "How many Raman points to place INSIDE each cell. 1 = cell centre only. >1 spreads points across "
    "the cell (centre + radial spokes for compact cells, along the spine for spindly ones) so you can "
    "measure within-cell chemical gradients. Points are named c<id>_p0, c<id>_p1, …\n\n"
    "This is the older spread layout, used only when there is no nucleus layer: with nuclei segmented, "
    "the A–G rules place the points instead.")
#: The A–G ruleset version (``cell_path_points.VERSION``) the A–G tooltip below describes. A test pins the
#: two equal, so a ruleset change that moves a letter cannot leave this text describing the old rules
#: (review 2026-10-02: version 2 moved B to halfway between C and E while this still said "just outside
#: the nucleus"; version 3 kept G in the cell body).
POINTS_PER_CELL_TOOLTIP_AG_VERSION = 3
POINTS_PER_CELL_TOOLTIP_AG = (
    "How many of the A–G points to place in each cell (1–7), in the rules' priority order: A (nuclear "
    "centre), B (in the cytoplasm, halfway along the path from C to E), C (nuclear edge), D (between A and "
    "C), then E, F, G out along the cell to the far end of its body (G) — G stays in the cell body, never "
    "out along a thin process. The points follow a path from the cell's OWN "
    "nucleus through the middle of the cell, so they work for tilted, curved and branched cells at any "
    "magnification.\n\n"
    "Each point keeps its letter's number in the name — A = c<id>_p0 … G = c<id>_p6 — so a point that "
    "fails the A–G QC and is left out leaves a gap (e.g. no _p6), never a renumbering. Cells touching the "
    "image edge or the well wall, without exactly one nucleus, or without usable cytoplasm get no points; "
    "the export says how many and why.")


def _sample_points_for_cell(cell, n, um_per_px=None):
    """Sample points to acquire *inside* one cell, in the cell's own coordinate frame (the SAME
    frame as ``cell['x'], cell['y']`` — its rasterised outline). Returns a list of ``(x, y)`` with
    the centre/body anchor first, so the caller feeds them through the identical pixel→stage
    conversion the centroid uses. ``n<=1`` or a cell without a usable outline falls back to the
    single centroid. Placement geometry is delegated to ``cell_sampling`` (radial for compact
    cells, medial-axis for spindly ones), which returns ``n`` points or refuses the cell by name.

    ``um_per_px`` is the scale in force, from ``image_scale.measurement_scale`` — the landmark fit
    where there is one. ``cell_sampling`` needs it to convert the two PHYSICAL limits it enforces
    (the optical separation floor it may relax down to, and one laser-spot diameter as a floor
    under the edge margin) out of micrometres and into this frame's pixels. Omitting it does not
    change the placement a well-behaved cell gets; it only means those two limits are not claimed
    (``info["floor_source"] == "pixels"``), which is why the app's cached sampler passes it and a
    pure unit test need not.

    MOVED here from ``napari_explorer`` (2026-07-09): the E13 extraction left this ``main()`` helper
    behind while the closures that call it (``_cached_sample_points`` + the preview/band/export
    paths below) moved into this module — so the references were dangling globals that raised
    ``NameError`` whenever those features ran (silently swallowed → the sample-points preview and
    those exports just did nothing). Defining it here as a real module global fixes them."""
    try:
        from raman.imaging import cell_sampling as _cs
        return _cs.points_for_outline(cell.get("outline"),
                                      (cell["x"], cell["y"]), n, um_per_px=um_per_px)
    except Exception:
        return [(float(cell["x"]), float(cell["y"]))]


def _landmark_z_list(state):
    """Per-landmark focus Z (µm) for the COMPLETE landmarks, in the SAME order as `_corner_pts` /
    `_read_stage_pairs` — so a calibration record's landmarks_px / _stage_um / _z_um line up row for
    row. A landmark with no Z typed yet contributes NaN rather than being dropped, which would silently
    shift every later row against the pixel/stage lists."""
    from raman.core import landmarks as _lmk
    out = []
    for lm in _lmk.complete_landmarks((state or {}).get("landmarks") or []):
        _z = lm.get("z")
        out.append(float("nan") if _z is None else float(_z))
    return out
