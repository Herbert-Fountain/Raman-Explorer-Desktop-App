"""Drift guard: build_art_from_merged must be a pure function of its BuildRecipe — exactly one
parameter (``recipe``), and no module-global DATA read outside a small pure-helper allowlist. This
structurally prevents the 'reach outside the recipe for a new input' regression the whole staleness
signature exists to prevent (a new input must go through BuildRecipe -> the fingerprint). Static:
symtable + inspect, no import of app modules' heavy deps beyond analysis_ingest itself. Mirrors
test_no_dangling_globals."""
import builtins
import inspect
import symtable

import raman.analysis.analysis_ingest as ai

# Module globals build_art_from_merged may legitimately reference (pure helpers/constants — NOT
# per-well data). Everything else it needs is a function-LOCAL import or comes off ``recipe``.
_ALLOWED_GLOBALS = {"np", "_STORE_DTYPE", "_fl_gate_applies"}
_BUILTINS = set(dir(builtins))


def _func_symbol(func_name):
    src = inspect.getsource(ai)
    top = symtable.symtable(src, ai.__file__, "exec")
    for child in top.get_children():
        if child.get_type() == "function" and child.get_name() == func_name:
            return child
    raise AssertionError(f"{func_name} not found in {ai.__file__}")


def test_build_takes_only_the_recipe():
    params = list(inspect.signature(ai.build_art_from_merged).parameters)
    assert params == ["recipe"], (
        f"build_art_from_merged must take exactly one param 'recipe' (a BuildRecipe carrying every "
        f"input); got {params}. A loose input arg re-opens the 'forgotten input' staleness bug.")


def test_build_reads_no_data_global_outside_allowlist():
    sym = _func_symbol("build_art_from_merged")
    referenced_globals = {s.get_name() for s in sym.get_symbols()
                          if s.is_global() and not s.is_assigned()}
    leaked = referenced_globals - _ALLOWED_GLOBALS - _BUILTINS
    assert not leaked, (
        "build_art_from_merged references module-global name(s) outside the pure-helper allowlist: "
        f"{sorted(leaked)}. Route per-well data through BuildRecipe (so it enters the fingerprint), "
        "or, if this is genuinely a pure helper/constant, add it to _ALLOWED_GLOBALS deliberately.")
