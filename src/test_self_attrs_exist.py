"""CI guard: no class reads a `self.x` attribute that nothing ever defines.

This closes a gap that `test_no_dangling_globals.py` structurally cannot cover, and the gap is exactly
the failure mode of the Phase-B closure→method decomposition.

Converting a closure in `TargetingWindow.open()` into a method has two halves. The call sites must be
rewired (`_refresh_band_list(...)` → `self._refresh_band_list(...)`), and every widget the closure read
out of `open()`'s scope must be *promoted* to an instance attribute (`self._band_list = band_list` at the
creation site). Miss the first half and the name becomes an unresolved global — a `NameError`, which the
symtable guard catches. Miss the SECOND half and you get `self._band_list` with no assignment anywhere:
an `AttributeError`, raised only when a user actually clicks that widget. No existing guard sees it, the
suite stays green, and the app breaks in Herb's hands.

So: for every class in `src/`, cross-check the attributes it READS against the attributes it DEFINES.

Two scoping rules, each justified by what the codebase actually contains:

  * Nested classes are excluded from their outer class's scope. `_ScaleBarROI` inside `TargetingWindow`
    has its OWN `self`; treating its `self._bar_len` as a read of `TargetingWindow._bar_len` is a false
    positive (it cost a real one during the B2 audit). Nested *functions* are NOT excluded — a callback
    defined inside a method closes over the same `self`, and that is precisely where converted closures
    reach for promoted widgets.

  * A class WITH base classes is checked for private (`_`-prefixed) attributes only, because a public one
    may be inherited from a base this test cannot see — `_DropWidget(QWidget)` reads `self.setAcceptDrops`,
    `_ScaleBarROI(pg.ROI)` reads `self.pen` / `self.state`. A class with NO bases has no such excuse, so
    every attribute it reads must be defined. Every promotion this repo makes is `_`-prefixed, so the
    strict half of the rule still covers the decomposition work end to end.
"""
import ast
import glob
import os

import pytest

HERE = os.path.dirname(__file__)

# Classes that assign attributes dynamically (`setattr(self, ...)`, `self.__dict__.update(...)`) cannot be
# reasoned about statically. None exist today; if one appears, name it here WITH a reason rather than
# weakening the check for everyone.
_DYNAMIC_ATTR_CLASSES: set[str] = set()


def _src_modules():
    # Source modules now live under the raman/ package tree (src/raman/**). Locate the package via
    # import so this guard is independent of where the test file itself sits, and recurse the whole tree.
    import raman
    root = os.path.dirname(raman.__file__)
    return [p for p in glob.glob(os.path.join(root, "**", "*.py"), recursive=True)
            if not os.path.basename(p).startswith(("test_", "_smoke", "conftest"))
            and os.path.basename(p) != "__init__.py"]


def _nested_class_spans(cls):
    """Line spans of ClassDefs nested inside `cls`; their methods bind a different `self`."""
    return [(n.lineno, n.end_lineno) for n in ast.walk(cls)
            if isinstance(n, ast.ClassDef) and n is not cls]


def _defines_attrs_dynamically(cls):
    for n in ast.walk(cls):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "setattr"
                and n.args and isinstance(n.args[0], ast.Name) and n.args[0].id == "self"):
            return True
    return False


def _class_defs_and_reads(cls):
    """-> (defined attrs, {attr: (module, first_lineno)} read off `self`). Split out so a class assembled
    from LOCAL mixin bases (e.g. TargetingWindow(SegmentationMixin, ...)) can be checked against the
    COMBINED defines of its whole family — a `self._x` set in one mixin / __init__ and read in another is
    correct, and auditing each class in isolation would false-positive on it."""
    spans = _nested_class_spans(cls)
    defined, read = set(), {}
    for stmt in cls.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined.add(stmt.name)
        elif isinstance(stmt, ast.Assign):
            defined.update(t.id for t in stmt.targets if isinstance(t, ast.Name))
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            defined.add(stmt.target.id)
    for n in ast.walk(cls):
        if not (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)
                and n.value.id == "self"):
            continue
        if n.attr.startswith("__") or any(lo <= n.lineno <= hi for lo, hi in spans):
            continue
        if isinstance(n.ctx, (ast.Store, ast.Del)):
            defined.add(n.attr)
        else:
            read.setdefault(n.attr, n.lineno)
    return defined, read


def _base_names(cls):
    return [b.id for b in cls.bases if isinstance(b, ast.Name)]


def _audit_class(cls):
    """Single-class audit (no cross-module family): {attr: lineno} for attrs read off `self` but never
    defined ON THIS class. Used by the scoping-rule unit tests below; the top-level guard uses the
    family-aware pass so a mixin can rely on attrs its concrete class (via a sibling/__init__) defines."""
    defined, read = _class_defs_and_reads(cls)
    private_only = bool(cls.bases)          # a subclass may inherit public attrs we cannot see
    return {a: ln for a, ln in read.items()
            if a not in defined and (a.startswith("_") or not private_only)}


def _classes(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    return [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]


def test_no_self_attribute_is_read_without_ever_being_defined():
    # Pass 1: gather every class across src/ (a class may be assembled from bases in OTHER modules —
    # TargetingWindow composes six mixin modules — so the family can't be resolved file-by-file).
    reg = {}   # name -> {mod, defined, read, bases, dynamic}
    for path in _src_modules():
        mod = os.path.basename(path)
        for cls in _classes(path):
            dyn = cls.name in _DYNAMIC_ATTR_CLASSES or _defines_attrs_dynamically(cls)
            d, r = _class_defs_and_reads(cls)
            # `bases` = plain-name bases (used to link LOCAL families); `n_bases` = ALL bases incl.
            # attribute form (`pg.ROI`) so a foreign base is never miscounted as "baseless".
            reg[cls.name] = {"mod": mod, "defined": d, "read": r, "bases": _base_names(cls),
                             "n_bases": len(cls.bases), "dynamic": dyn}

    def ancestors(name, seen=None):
        """`name` + its LOCAL base classes, transitively (a leaf's full inheritance closure)."""
        seen = seen or set()
        if name in seen or name not in reg:
            return set()
        seen.add(name)
        acc = {name}
        for b in reg[name]["bases"]:
            acc |= ancestors(b, seen)
        return acc

    # A LEAF is a class not used as a base by any local class — i.e. one actually instantiated. Its
    # `self` is that concrete type, so a method anywhere in its inheritance closure (incl. a mixin base)
    # sees the union of the whole family's attributes. That is exactly why a mixin reading `self._x` set
    # in __init__ or a sibling mixin is correct.
    used_as_base = {b for info in reg.values() for b in info["bases"] if b in reg}
    leaves = [c for c in reg if c not in used_as_base]
    def _has_foreign_base(m):
        # any base that is NOT a local class: an attribute base (pg.ROI), or a name base not in reg (QWidget).
        return reg[m]["n_bases"] > sum(1 for b in reg[m]["bases"] if b in reg)

    fam_members = {d: ancestors(d) for d in leaves}
    fam_defined = {d: set().union(*(reg[m]["defined"] for m in fam_members[d])) for d in leaves}
    fam_foreign = {d: any(_has_foreign_base(m) for m in fam_members[d]) for d in leaves}

    problems = []
    for name, info in reg.items():
        if info["dynamic"]:
            continue
        fams = [d for d in leaves if name in fam_members[d]] or [name]
        valid = set().union(*(fam_defined.get(d, info["defined"]) for d in fams))
        # A family with a base we can't see (QWidget, pg.ROI, ...) may supply public attrs -> private-only.
        private_only = any(fam_foreign.get(d, bool(info["bases"])) for d in fams)
        for attr, lineno in sorted(info["read"].items()):
            if attr in valid:
                continue
            if attr.startswith("_") or not private_only:
                problems.append(f"{info['mod']}:{lineno}  {name}.self.{attr}")

    assert not problems, (
        "These attributes are read off `self` but never assigned or defined on the class — an "
        "AttributeError waiting for the user who touches that widget:\n  "
        + "\n  ".join(problems)
        + "\n\nIf this fired while converting a closure to a method: you rewired the call sites but "
          "forgot to promote the widget (`self._x = x` at its creation site, keeping the local for the "
          "closures that still use it)."
    )


# --- the guard's own scoping rules, pinned so a future edit cannot silently loosen them ----------

def _cls(src):
    return next(n for n in ast.walk(ast.parse(src)) if isinstance(n, ast.ClassDef))


def test_flags_an_attribute_that_is_read_but_never_promoted():
    """The exact Phase-B mistake: the call site was rewired, the promotion was forgotten."""
    missing = _audit_class(_cls("class W:\n"
                               "    def open(self):\n"
                               "        band_list = make()\n"          # promotion FORGOTTEN
                               "    def _refresh(self):\n"
                               "        self._band_list.clear()\n"))
    assert set(missing) == {"_band_list"}


def test_accepts_an_attribute_promoted_anywhere_in_the_class():
    """Promotion happens inside the giant `open()` builder, not in `__init__`."""
    missing = _audit_class(_cls("class W:\n"
                                "    def open(self):\n"
                                "        band_list = make()\n"
                                "        self._band_list = band_list\n"
                                "    def _refresh(self):\n"
                                "        self._band_list.clear()\n"))
    assert missing == {}


def test_accepts_a_sibling_method_reference():
    """`self._refresh_band_list()` resolves to the method, not a missing attribute — this is what makes
    the forward `self.`-rewrite that breaks a closure CYCLE legal."""
    missing = _audit_class(_cls("class W:\n"
                                "    def _soon(self):\n"
                                "        self._refresh()\n"
                                "    def _refresh(self):\n"
                                "        pass\n"))
    assert missing == {}


def test_a_nested_class_has_its_own_self():
    """`_ScaleBarROI._bar_len` is not `TargetingWindow._bar_len`; counting it was a real false positive."""
    missing = _audit_class(_cls("class Outer:\n"
                                "    def build(self):\n"
                                "        class _ROI:\n"
                                "            def paint(self):\n"
                                "                return self._bar_len\n"))
    assert missing == {}


def test_a_nested_function_shares_the_outer_self():
    """A callback defined inside a method closes over the same `self` — converted closures live here, so
    this must NOT be skipped along with nested classes."""
    missing = _audit_class(_cls("class W:\n"
                                "    def build(self):\n"
                                "        def _on_click():\n"
                                "            self._plot.clear()\n"))
    assert set(missing) == {"_plot"}


def test_a_subclass_may_inherit_public_attrs_but_not_private_ones():
    src = ("class W(QWidget):\n"
           "    def build(self):\n"
           "        self.setAcceptDrops(True)\n"       # inherited from the Qt base → allowed
           "        self._helper()\n")                 # private, undefined → flagged
    assert set(_audit_class(_cls(src))) == {"_helper"}


def test_a_baseless_class_must_define_every_attribute_it_reads():
    missing = _audit_class(_cls("class Plain:\n"
                                "    def go(self):\n"
                                "        return self.total\n"))
    assert set(missing) == {"total"}


def test_tuple_unpacking_and_augmented_assignment_count_as_definitions():
    missing = _audit_class(_cls("class W:\n"
                                "    def a(self):\n"
                                "        self._x, self._y = 1, 2\n"
                                "    def b(self):\n"
                                "        return self._x + self._y\n"))
    assert missing == {}


def test_dynamic_setattr_classes_are_skipped_not_silently_passed():
    assert _defines_attrs_dynamically(_cls("class W:\n"
                                           "    def go(self, k):\n"
                                           "        setattr(self, k, 1)\n"))
    assert not _defines_attrs_dynamically(_cls("class W:\n"
                                               "    def go(self):\n"
                                               "        self._x = 1\n"))


@pytest.mark.parametrize("name", ["TargetingWindow", "ExploreWindow"])
def test_the_decomposition_targets_are_actually_covered(name):
    """Guard the guard: if these classes ever stop being found, the check silently covers nothing."""
    found = [c for p in _src_modules() for c in _classes(p) if c.name == name]
    assert len(found) == 1, f"{name} not found — the audit would silently skip the god-class"
