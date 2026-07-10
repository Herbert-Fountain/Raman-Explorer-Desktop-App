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
    return [p for p in glob.glob(os.path.join(HERE, "*.py"))
            if not os.path.basename(p).startswith(("test_", "_smoke", "conftest"))]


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


def _audit_class(cls):
    """-> {attr: first_lineno} for attributes read off `self` but never defined on the class."""
    spans = _nested_class_spans(cls)
    defined, read = set(), {}

    # Names the class body itself binds: methods, class-level assignments, dataclass fields.
    for stmt in cls.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined.add(stmt.name)
        elif isinstance(stmt, ast.Assign):
            defined.update(t.id for t in stmt.targets if isinstance(t, ast.Name))
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
            defined.add(stmt.target.id)

    # Every `self.<attr>` in the class's own scope, split by load vs store. Walking Attribute nodes
    # (rather than assignment targets) picks up tuple unpacking, AnnAssign, `for self.x in ...` and
    # `with ... as self.x` for free.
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

    private_only = bool(cls.bases)          # a subclass may inherit public attrs we cannot see
    return {a: ln for a, ln in read.items()
            if a not in defined and (a.startswith("_") or not private_only)}


def _classes(path):
    tree = ast.parse(open(path, encoding="utf-8").read())
    return [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]


def test_no_self_attribute_is_read_without_ever_being_defined():
    problems = []
    for path in _src_modules():
        mod = os.path.basename(path)
        for cls in _classes(path):
            if cls.name in _DYNAMIC_ATTR_CLASSES or _defines_attrs_dynamically(cls):
                continue
            for attr, lineno in sorted(_audit_class(cls).items()):
                problems.append(f"{mod}:{lineno}  {cls.name}.self.{attr}")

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
