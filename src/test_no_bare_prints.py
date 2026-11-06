"""Guard: no bare `print()` on the GUI app path; a ratchet on the dual-use pipeline modules.

Why this exists. `app_logging.get_logger` was added (roadmap E10) so that extracted, Qt-free logic has a
log sink. Its own docstring is explicit that it "does NOT mass-rewrite the existing prints". The
CODEBASE_HEALTH item that *bundles* the logger adoption with "convert the 182 print()s" was ticked when
only the `except: pass` half and ~24 session_io prints were done, so 128 library-path prints survived in
the app path. A `print` in a packaged GUI app goes to a stdout nobody reads: it has no level, no logger
name, no timestamp, and cannot be filtered or routed to the in-app status box. Worse, a diagnostic that
loses DATA looks exactly like one that failed to repaint an icon.

Two different rules, because the modules are two different kinds of thing:

  * GUI_PATH — imported by the running application and never used as a command-line script. A print here
    is always wrong. The allowance is 0 and it is not negotiable.

  * DUAL_USE — modules with an `if __name__ == "__main__":` block that are ALSO imported by the app.
    Prints inside the CLI block are the script's user interface and must stay. Prints in the library
    functions should still become logs, but converting them needs per-site care: `preprocess._process_one`
    may run inside a multiprocessing worker (where the parent's logging configuration does not propagate),
    and `segment_mosaic.prog` / `stitch_montage.prog` are progress callbacks whose stdout IS the UX.
    Until that increment lands, this test pins the count so it cannot grow.

The ratchet only ever goes DOWN. If you convert a site, lower the number in the same commit.
"""
import ast
import os

import pytest

import glob as _glob

import raman as _raman
_RAMAN_ROOT = os.path.dirname(_raman.__file__)


def _locate(module):
    """Absolute path of a source module by basename — now under raman/<pkg>/."""
    hits = _glob.glob(os.path.join(_RAMAN_ROOT, "**", module), recursive=True)
    assert len(hits) == 1, f"expected exactly one {module}, found {hits}"
    return hits[0]


# Imported by the app, never run as a script. Bare print() is a defect.
GUI_PATH = (
    "targeting_window.py",
    # TargetingWindow subsystem mixins + shared preamble (E14 god-class split) — all GUI-path.
    "targeting_common.py",
    "targeting_segmentation.py",
    "targeting_acquisition.py",
    "targeting_registration.py",
    "targeting_gating.py",
    "targeting_display.py",
    "targeting_session.py",
    # analysis panel modules extracted from napari_explorer.main() (E13-B) — also GUI-path.
    "ask_panel.py",
    "group_stats_panel.py",
    "heatmap_panel.py",
    "help_panel.py",
    "clustering_panel.py",
    # ...and three more the hand-maintained list had drifted behind, added 2026-09-24 with the Cell Spectra
    # Figure tab, which was outside it on the day it was written. A GUI-path module that is not listed here
    # is one where the first print() lands unseen: under this app's logging configuration a print has no
    # level and cannot be routed, so a diagnostic written as a print is one nobody will ever read.
    # `results_window.py` and `analysis_panel.py` are the other two still outside it: neither has a
    # module-level logger, which `test_the_gui_path_modules_all_have_a_module_logger` requires first, and
    # giving them one belongs in a commit about those modules rather than in this one.
    "cell_spectra_panel.py",
    "cell_spectra_figure.py",
    "field_reconstruction_panel.py",
    "napari_explorer.py",
    "explore_window.py",
    "embedding_cache.py",
    "zoom_contrast_section.py",
    "zoom_engine.py",
    "zoom_figure_canvas.py",
    "zoom_figure_export.py",
    "zoom_figure_files.py",
    "zoom_figure_panel.py",
    "zoom_figure_sections.py",
    "zoom_preview.py",
    "zoom_sections.py",
)

# module -> prints outside the `if __name__ == "__main__":` block, as counted by `_library_prints` below.
#
# Deliberately conservative: a print inside a `main()`/`_cli()` helper that only the CLI block ever calls
# still counts here, because proving reachability statically is not worth the machinery for a ratchet that
# can only move one way. The number overstates the debt; it never understates it.
DUAL_USE_CEILING = {
    "cells.py": 18,
    # 9 -> 10 (2026-07-21): the arPLS non-convergence QC line added in b366029 reports how many spectra
    # hit max_iter WITHOUT meeting tol — previously a SILENT failure. It is the 10th line of the one
    # contiguous CLI report block in `_process_one` (lines ~401-473), every sibling of which is a print,
    # and `_process_one` is reachable ONLY via `main()` <- the `__main__` block. Deliberately NOT a log,
    # for the reason this module's own docstring gives: `_process_one` may run inside a multiprocessing
    # worker where the parent's logging configuration does not propagate, so a log can vanish exactly
    # where this diagnostic matters — and at this project's default level a converted `_logger.debug`
    # would disappear from the CLI report outright. Raising a ratchet is a real weakening, so it is
    # recorded here rather than done quietly: the whole `_process_one` report block remains a conversion
    # candidate, to be moved to logs together (not one line at a time) once the worker-logging question
    # is settled.
    "preprocess.py": 10,
    "register_landmarks.py": 14,
    "segment_mosaic.py": 8,
    "stitch_montage.py": 9,
    "targeted_acquisition.py": 9,
}


def _cli_line_ranges(tree):
    """Line spans of `if __name__ == "__main__":` blocks — prints inside them are the CLI's interface."""
    out = []
    for n in tree.body:
        if (isinstance(n, ast.If) and isinstance(n.test, ast.Compare)
                and isinstance(n.test.left, ast.Name) and n.test.left.id == "__name__"):
            out.append((n.lineno, n.end_lineno))
    return out


def _print_calls(tree):
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print"]


def _library_prints(path):
    """print() calls that execute when the module is IMPORTED, not run as a script."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    cli = _cli_line_ranges(tree)
    return [c for c in _print_calls(tree)
            if not any(a <= c.lineno <= b for a, b in cli)]


@pytest.mark.parametrize("module", GUI_PATH)
def test_gui_path_module_has_no_bare_print(module):
    path = _locate(module)
    offenders = _print_calls(ast.parse(open(path, encoding="utf-8").read()))
    lines = [c.lineno for c in offenders]
    assert not offenders, (
        f"{module}: {len(offenders)} bare print() at lines {lines}. "
        f"Use the module logger (`_logger.debug/info/warning`) — a print in the GUI app path has no "
        f"level and cannot be routed or filtered."
    )


@pytest.mark.parametrize("module", sorted(DUAL_USE_CEILING))
def test_dual_use_library_prints_do_not_grow(module):
    """A ratchet, not a ban: the CLI block keeps its prints, the library half shrinks over time."""
    path = _locate(module)
    n = len(_library_prints(path))
    ceiling = DUAL_USE_CEILING[module]
    assert n <= ceiling, (
        f"{module}: {n} library-path print() calls, ceiling {ceiling}. "
        f"New prints in imported code must be logs."
    )
    assert n == ceiling, (
        f"{module}: {n} library-path print() calls but the ceiling says {ceiling}. "
        f"You converted some — lower the ceiling in DUAL_USE_CEILING in the same commit."
    )


def test_the_gui_path_modules_all_have_a_module_logger():
    """The replacement has to exist before the print can go away. A module may DEFINE its own logger
    (`_logger = _get_logger(...)`) or IMPORT the shared one (the E14 targeting mixins pull `_logger` from
    targeting_common) — both make `_logger.<level>(...)` a valid alternative to `print`."""
    for module in GUI_PATH:
        src = open(_locate(module), encoding="utf-8").read()
        tree = ast.parse(src)
        has_logger = any(
            (isinstance(n, ast.Assign)
             and any(isinstance(t, ast.Name) and t.id == "_logger" for t in n.targets))
            or (isinstance(n, ast.ImportFrom)
                and any((a.asname or a.name) == "_logger" for a in n.names))
            for n in tree.body)
        assert has_logger, f"{module} has no module-level logger (defined or imported)"


# ---------------------------------------------------------------------------------------------
# The levels are the whole point, and `debug` is invisible at the default root level.
#
# These diagnostics report a failure that LOSES data, session state, science, or acquisition
# targets. If one is ever downgraded to `debug`, the operator stops seeing it and the app goes back
# to failing silently — which is the exact defect this work removed. An adversarial review of the
# original grading caught one such site (`[session] display restore skipped`, which guards the sole
# restore of `subtract_background`, a Raman analysis flag, behind ~34 throwing widget calls).
#
# Keyed by a distinctive substring of the message, so the test survives reformatting.
# ---------------------------------------------------------------------------------------------
LOUD = "warning", "error", "exception", "critical"

# The TargetingWindow controller is split across targeting_window.py + subsystem mixins (E14), so these
# diagnostics now live in whichever mixin owns their code path (session/segmentation/gating/...). Search
# the whole targeting_* family for each needle rather than pinning a single file.
def _targeting_family():
    import glob
    return sorted(glob.glob(os.path.join(_RAMAN_ROOT, "targeting", "targeting_*.py")))


MUST_BE_LOUD = [
    "[session] landmark restore skipped",      # wrong stage coords -> wrong acquisition
    "[session] scan apply skipped",            # loses which cells were measured
    "[session] gate recompute skipped",        # excluded cells leak into analysis
    "[session] focal-band restore skipped",    # loses acquisition band bookkeeping
    "[session] display restore skipped",       # guards subtract_background (see above)
    "[session] results snapshot skipped",      # session saved without its Results
    "[cell-edit] labels rebuild skipped",      # stale labels -> wrong per-cell Raman
    "[exclusions] header migrate skipped",     # corrupts the exclusion audit trail
    "[blanks] mask reconstruction failed",     # drops nucleus footprint clipping
    "band-results rehydrate skipped",          # session silently loses its Raman
    # Per-colour restore (2026-09-14) reworded the old single-image "[session] FL image apply skipped".
    "[session] applying the {_label} fluorescence image failed",   # session opens missing a colour
]


def _logger_calls(path):
    """(level, message_source) for every `_logger.<level>(<one arg>)` call in the module."""
    src = open(path, encoding="utf-8").read()
    out = []
    for n in ast.walk(ast.parse(src)):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and isinstance(n.func.value, ast.Name) and n.func.value.id == "_logger"
                and n.args):
            seg = ast.get_source_segment(src, n.args[0]) or ""
            out.append((n.func.attr, seg))
    return out


@pytest.mark.parametrize("needle", MUST_BE_LOUD)
def test_data_losing_diagnostics_are_not_downgraded_to_debug(needle):
    calls = [c for path in _targeting_family() for c in _logger_calls(path)]
    matches = [(lvl, seg) for lvl, seg in calls if needle in seg]
    assert matches, f"targeting_*: no logger call carrying {needle!r} — was the message reworded?"
    for lvl, _seg in matches:
        assert lvl in LOUD, (
            f"targeting_*: {needle!r} logs at {lvl!r}. At the default root level (INFO) `debug` emits "
            f"NOTHING, so this failure would be silent again. Keep it at warning/error."
        )


def test_the_explore_mask_reconstruction_notice_is_not_debug():
    """`info`, deliberately: it is a success message, not a failure, but it records that a label mask
    was written into session state — so it must still be visible at the default level."""
    calls = _logger_calls(_locate("explore_window.py"))
    lvl = next(l for l, s in calls if "[Explore] reconstructed cell mask" in s)
    assert lvl == "info"
