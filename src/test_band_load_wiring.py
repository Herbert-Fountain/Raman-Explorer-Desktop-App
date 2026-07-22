"""Structural guard for the science-critical wiring inside `TargetingWindow._load_band_result`.

Why this exists. `_load_band_result` (the per-band "Load band result…" handler) merges one band's WITec
spectra into the running `band_results` that feeds the Explore spectral viewer and the downstream
analysis. The B2.37 dual review confirmed a real, pre-existing gap: no committed *runtime* test drives
this method, because doing so needs a real WITec per-band export the repo does not carry (the standing
`data/targeting/fixtures/` blocker) and the method stamps `band_timestamps` from `datetime.now()`, so a
byte-for-byte before/after fingerprint would be nondeterministic. The one band-loader golden used to
exercise the *bulk* `_load_band_results` (plural); that loader and its button were deleted on
2026-07-22 (import is strictly one file per focal band) and the golden was RE-HOMED onto this method,
so the merged-analysis contract is now pinned here at runtime as well as structurally.

So the runtime behaviour is unpinned. Until the fixture lands, this file pins the WIRING structurally
(AST), which is weaker than a behavioural test but catches exactly the regressions the review named:
seeding from the wrong source (replace instead of accumulate), dropping the reader-reuse (forcing a
second file read on a possibly-different wavenumber axis), or losing the measured_ids / bands_collected
bookkeeping. It is honest about being structural, not behavioural — see the module docstring note in
`RESEARCH_NOTEBOOK.md` about the fixture-backed follow-up.
"""
import ast
import glob
import os

import raman as _raman
_SRC = os.path.join(os.path.dirname(_raman.__file__), "targeting")   # targeting_* now live in raman/targeting/
# The TargetingWindow controller is split across targeting_window.py + its subsystem mixins
# (targeting_acquisition.py holds the band-load/merge methods, E14). Search the whole family so this
# guard follows a method wherever it lives.
_FAMILY = sorted(glob.glob(os.path.join(_SRC, "targeting_*.py")))


def _method(name):
    for path in _FAMILY:
        src = open(path, encoding="utf-8").read()
        fn = next((n for n in ast.walk(ast.parse(src))
                   if isinstance(n, ast.FunctionDef) and n.name == name), None)
        if fn is not None:
            return src, fn
    raise AssertionError(f"{name} not found in the targeting_* module family")


def _merge_call(fn):
    calls = [n for n in ast.walk(fn)
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "merge_band_results"]
    assert len(calls) == 1, f"expected exactly one merge_band_results call, found {len(calls)}"
    return calls[0]


def test_the_per_band_merge_accumulates_from_existing_band_results():
    """seed= must read the CURRENT band_results, or each band REPLACES the last instead of accumulating."""
    src, fn = _method("_load_band_result")
    call = _merge_call(fn)
    kw = {k.arg: k.value for k in call.keywords}
    assert "seed" in kw, (
        "merge_band_results must be called with seed=<existing band_results>; without it, loading a band "
        "REPLACES the accumulated spectra instead of adding to them — the Explore viewer would show only "
        "the last band."
    )
    seed_src = ast.get_source_segment(src, kw["seed"])
    assert "band_results" in seed_src, (
        f"seed must read the existing band_results (got seed={seed_src!r}); seeding from anything else "
        f"silently changes which spectra accumulate."
    )


def test_the_merge_reuses_the_already_read_spectra_via_reader():
    """reader= reuses the (names_spec, _wn) already read; dropping it forces a SECOND file read, which can
    land on a different wavenumber axis and corrupt the merge."""
    src, fn = _method("_load_band_result")
    call = _merge_call(fn)
    kw = {k.arg: k.value for k in call.keywords}
    assert "reader" in kw, (
        "merge_band_results must be passed reader=<lambda reusing names_spec/_wn>; without it the file is "
        "read a second time and a wavenumber-axis mismatch could silently corrupt the merged spectra."
    )


def test_the_merged_result_is_committed_to_state():
    src, fn = _method("_load_band_result")
    sets = [n for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "_set_band_results"]
    assert sets, "the merged band_results must be committed via self._set_band_results(...)"


def test_measured_ids_are_unioned_not_overwritten():
    """The measured set must GROW as bands load; an overwrite would lose earlier bands' cells."""
    src, fn = _method("_load_band_result")
    # find:  self._state["measured_ids"] = <rhs>   and require the rhs to reference measured_ids (a union)
    assigns = []
    for n in ast.walk(fn):
        if isinstance(n, ast.Assign):
            for t in n.targets:
                if (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Attribute)
                        and t.value.attr == "_state" and isinstance(t.slice, ast.Constant)
                        and t.slice.value == "measured_ids"):
                    assigns.append(n)
    assert assigns, "expected an assignment to self._state['measured_ids']"
    rhs = ast.get_source_segment(src, assigns[0].value)
    assert "measured_ids" in rhs, (
        f"measured_ids must be UNIONED with the existing set (got rhs={rhs!r}); a plain overwrite would "
        f"drop the cells measured by previously-loaded bands."
    )


def test_a_completed_band_is_recorded_in_bands_collected():
    src, fn = _method("_load_band_result")
    hits = [n for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
            and n.func.attr == "setdefault"
            and n.args and isinstance(n.args[0], ast.Constant)
            and n.args[0].value == "bands_collected"]
    assert hits, "a matched band must be recorded in _state['bands_collected']"
