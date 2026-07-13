"""Guard against UNRESOLVABLE GLOBAL REFERENCES — a name used in a function that is not defined at
module level, is not a builtin, and is not a local/enclosing binding. Such a name raises ``NameError``
the moment that code path runs. Because those paths are frequently inside ``try/except`` (or simply not
exercised by the GUI golden), the failure is *silent* — the feature just does nothing.

This bug class bit this codebase three times, all found on 2026-07-09 and all invisible to the golden:
  * ``_sample_points_for_cell`` — the per-cell acquisition-point expander, left in ``napari_explorer`` by
    the E13 extraction while its call sites (incl. the WITec band export) moved to ``targeting_window``.
  * ``_build_from_band_results`` — an ``ExploreWindow`` closure called by name from ``targeting_window``.
  * ``ids`` / ``finite`` / ``pos`` — left dangling in the FL-threshold *release* branch when the split
    math was delegated to ``gating.py`` (a same-day P0-3 regression).

``symtable`` resolves each reference statically: a symbol that ``is_global()`` (not local, not
free/enclosing) and is never assigned must resolve to a module global at runtime; if the module does not
define it and it is not a builtin, it is unresolvable. Pure, fast, no imports of the modules under test.
"""
import builtins
import glob
import os
import symtable

HERE = os.path.dirname(__file__)
_BUILTINS = set(dir(builtins))


def _dangling(path):
    """Return ``{name: [enclosing functions]}`` for every unresolvable global reference in ``path``."""
    top = symtable.symtable(open(path, encoding="utf-8").read(), path, "exec")
    module_names = set(top.get_identifiers())        # every name bound at module scope (def/import/=)
    out = {}

    def walk(sym):
        for child in sym.get_children():
            if child.get_type() == "function":
                for s in child.get_symbols():
                    if s.is_global() and not s.is_assigned():
                        nm = s.get_name()
                        if (nm not in module_names and nm not in _BUILTINS
                                and not nm.startswith("__")):
                            out.setdefault(nm, []).append(child.get_name())
            walk(child)

    walk(top)
    return out


def _app_modules():
    # Source modules now live under the raman/ package tree (src/raman/**). Locate the package via
    # import so this guard is independent of where the test file itself sits, and recurse the whole tree.
    import raman
    root = os.path.dirname(raman.__file__)
    return [p for p in glob.glob(os.path.join(root, "**", "*.py"), recursive=True)
            if not os.path.basename(p).startswith(("test_", "_smoke", "conftest"))
            and os.path.basename(p) != "__init__.py"]


def test_no_unresolvable_global_references():
    problems = {}
    for p in _app_modules():
        d = _dangling(p)
        if d:
            problems[os.path.basename(p)] = d
    assert not problems, (
        "Unresolvable global reference(s) — a name is used but is not defined at module level, is not a "
        "builtin, and is not local/enclosing, so it raises NameError when that code path runs (often "
        f"silently, inside try/except). Define the name, import it, or fix the typo:\n{problems}")
