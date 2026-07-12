"""targeting_window.py — the Targeting Setup mode (full-window) as a controller class (E13, stage D).

`TargetingWindow` is the extracted `napari_explorer.main()._open_targeting_setup_window` — at ~7800
lines and 200+ nested functions + 2 nested classes (`_ScaleBarROI`, `_NucSegSignals`),
by far the largest builder. It owns the Targeting Setup panel: bright-field load + display, cell/nucleus
segmentation and manual mask editing, FL channel gating, focal Z-banding, and the WITec point-list
export.

Extracted with the same size-safe, mechanically-provable transform as `ExploreWindow` (stage C): the
body is moved **verbatim** (every nested closure + class stays nested inside ``open()``, closing over
``open()``'s locals exactly as before), and only the capture surface changes. `symtable.get_frees()`
proved that surface is exactly 12 free vars, all read-only in scope:

    cfg, root, viewer, QTimer, _DropWidget, _explore_source, _targeting_session_ops,
    _targeting_setup_windows, _targeting_shared, _compute_results_snapshot,
    _results_embcache_path, _results_snapshot_csv

``open()`` opens with a capture-binding preamble rebinding all 12 from ``self`` to their original local
names, so the ~7800 lines below are byte-for-byte identical to the original. ``_targeting_setup_windows``
(the singleton registry) and ``_targeting_session_ops`` / ``_targeting_shared`` are injected BY
REFERENCE and mutated in place; the last three captures are the Results-mode helpers ``main()`` defines
after this function, injected as callables.

``main()`` constructs the instance after those Results helpers exist and keeps a thin
``_open_targeting_setup_window`` delegator (up where the function was) that closes over the instance —
so all call sites are unchanged.
"""
from __future__ import annotations

import targeting_geometry as _tgeo
from app_logging import get_logger as _get_logger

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
# FL overlay colour map (name -> RGB); the LUT ramps alpha with intensity. Pure constant.
_FL_COLORS = {"blue": (40, 90, 255), "green": (0, 220, 0),
              "magenta": (230, 0, 230), "cyan": (0, 210, 210),
              "red": (255, 40, 40), "gray": (235, 235, 235)}

# Schema version STAMPED into every session we write (v3 adds the FL image + display settings).
# Its reader-side counterpart is ``session_io._KNOWN_SCHEMA_VERSION``, which flags a session written
# by a NEWER app. The two are separate constants and must be bumped together; see the roadmap note.
_SESSION_SCHEMA_VERSION = 3

# Hard-coded BL/TL/TR/BR stage coordinates (µm) for the "Fill test defaults (temp)" dev checkbox, which
# pre-populates the four landmark stage fields so the fit can be exercised without a real stage. Pure constant
# (Phase-B lift out of open()); consumed only by _on_toggle_test_defaults.
_STAGE_TEST_DEFAULTS = [
    (-531.7, -1506.4),   # BL
    (-531.6, 288.2),     # TL
    (1263.0, 287.9),     # TR
    (1263.0, -1506.4),   # BR
]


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


def _exclusions_log_path():
    """Working path for the exclusions audit trail. Kept in a neutral,
    per-process temp file — NOT the WITec output folder — and bundled into
    the session zip on save (the session, not the export folder, is where
    this audit trail belongs); restored from the zip on session load."""
    import os as _osx, tempfile as _tf
    return _osx.path.join(
        _tf.gettempdir(), f"raman_explorer_exclusions_log_{_osx.getpid()}.csv")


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


def _sample_points_for_cell(cell, n):
    """Sample points to acquire *inside* one cell, in the cell's own coordinate frame (the SAME
    frame as ``cell['x'], cell['y']`` — its rasterised outline). Returns a list of ``(x, y)`` with
    the centre/body anchor first, so the caller feeds them through the identical pixel→stage
    conversion the centroid uses. ``n<=1`` or a cell without a usable outline falls back to the
    single centroid. Placement geometry is delegated to ``cell_sampling`` (radial for compact
    cells, medial-axis for spindly ones).

    MOVED here from ``napari_explorer`` (2026-07-09): the E13 extraction left this ``main()`` helper
    behind while the closures that call it (``_cached_sample_points`` + the preview/band/export
    paths below) moved into this module — so the references were dangling globals that raised
    ``NameError`` whenever those features ran (silently swallowed → the sample-points preview and
    those exports just did nothing). Defining it here as a real module global fixes them."""
    try:
        import cell_sampling as _cs
        return _cs.points_for_outline(cell.get("outline"),
                                      (cell["x"], cell["y"]), n)
    except Exception:
        return [(float(cell["x"]), float(cell["y"]))]
