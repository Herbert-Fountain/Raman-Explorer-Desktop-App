"""Tests for tools/refactor/promote.py — the Phase-B `self._x = x` inserter.

Four hand-rolled attempts at this insertion each broke on a different shape, and every one of them was a
syntax error or a silent unsafety I only caught because a guard fired. Each shape is pinned here, plus the
two cases the tool must REFUSE rather than guess:

  * a name bound on only ONE branch of a try/except — promoting it yields `self._x` undefined on the other
    path, and `test_self_attrs_exist` cannot see that (it looks for a static assignment, which exists);
  * a name REBOUND more than once — the identity seam (`self._x` and the surviving local being the same
    object) only holds when the binding happens once and is thereafter mutated in place.

The rule the tool implements: take the indent from the statement's FIRST line, insert after its LAST,
where "the statement" is the enclosing `Try` when the binding is conditional.
"""
import ast
import os
import sys
import textwrap

import pytest

_TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "refactor")
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

promote = pytest.importorskip("promote", reason="tools/refactor not present")


def _promoted_line(out, attr):
    return next(l for l in out.split("\n") if l.strip().startswith(attr + " ="))


def test_single_line_binding():
    src = textwrap.dedent('''\
        class W:
            def open(self):
                plot = make()
                use(plot)
        ''')
    out = promote.apply(src, "plot")
    ast.parse(out)
    lines = out.split("\n")
    assert lines[3].strip() == "self._plot = plot"
    assert lines[3].startswith(" " * 8)                 # matches the statement's indent
    assert lines[4].strip() == "use(plot)"              # inserted AFTER, local survives


def test_multi_line_constructor_inserts_after_the_closing_paren():
    """B2.21 + B2.36: insert after the LAST line, but take the indent from the FIRST."""
    src = textwrap.dedent('''\
        class W:
            def open(self):
                item = ImageItem(
                    axisOrder='row-major',
                    autoDownsample=False)
                use(item)
        ''')
    out = promote.apply(src, "item")
    ast.parse(out)
    lines = out.split("\n")
    assert lines[5].strip() == "self._item = item"      # after the closing paren
    assert lines[5].startswith(" " * 8) and not lines[5].startswith(" " * 12)


def test_compound_line_uses_the_lines_indent_not_col_offset():
    """B2.31: `a = W(); x = L(a)` — ast.Assign.col_offset for `x` is mid-line."""
    src = textwrap.dedent('''\
        class W:
            def open(self):
                tbl = QWidget(); lay = QVBoxLayout(tbl)
                use(lay)
        ''')
    out = promote.apply(src, "lay")
    ast.parse(out)
    line = _promoted_line(out, "self._lay")
    assert line == " " * 8 + "self._lay = lay"


def test_conditional_binding_on_every_path_inserts_after_the_whole_try():
    """B2.29: both branches bind it, so it is always defined; promote after the Try."""
    src = textwrap.dedent('''\
        class W:
            def open(self):
                try:
                    poly = Curve()
                    add(poly)
                except Exception:
                    poly = None
                use(poly)
        ''')
    out = promote.apply(src, "poly")
    ast.parse(out)
    lines = out.split("\n")
    assert lines[7].strip() == "self._poly = poly"      # after the except block
    assert lines[7].startswith(" " * 8)                 # the Try's indent, not the branch's
    assert lines[8].strip() == "use(poly)"


# --- and the half that matters: it must REFUSE what it cannot prove safe -----------------------

def test_refuses_a_binding_that_only_one_branch_makes():
    """If `except` does not bind it, `self._x` is undefined on that path — an AttributeError that
    test_self_attrs_exist cannot catch, because the static assignment in `try` still exists."""
    src = textwrap.dedent('''\
        class W:
            def open(self):
                try:
                    poly = Curve()
                except Exception:
                    log("no curve")
                use(poly)
        ''')
    with pytest.raises(promote.PromotionUnsafe, match="NOT on every path"):
        promote.apply(src, "poly")


def test_refuses_a_rebound_name():
    """The identity seam holds only for one binding thereafter mutated in place."""
    src = textwrap.dedent('''\
        class W:
            def open(self):
                cache = {}
                cache = reset(cache)
                use(cache)
        ''')
    with pytest.raises(promote.PromotionUnsafe, match="rebound"):
        promote.apply(src, "cache")


def test_refuses_an_unknown_name():
    with pytest.raises(promote.PromotionUnsafe, match="no assignment"):
        promote.apply("class W:\n    pass\n", "nope")


def test_mutated_in_place_container_is_allowed():
    """`_bc_vals`, `_lod_detail_region`, `_cell_fill_items`, `_ld_resyncers` are all this shape."""
    src = textwrap.dedent('''\
        class W:
            def open(self):
                vals = {"bf": [0, 0]}
                vals["fl"] = [0, 0]
                use(vals)
        ''')
    out = promote.apply(src, "vals")
    ast.parse(out)
    assert _promoted_line(out, "self._vals") == " " * 8 + "self._vals = vals"


def test_explicit_attr_name_is_honoured():
    src = "class W:\n    def open(self):\n        _bc_vals = {}\n"
    out = promote.apply(src, "_bc_vals", attr="self._bc_vals")
    assert _promoted_line(out, "self._bc_vals") == " " * 8 + "self._bc_vals = _bc_vals"


def test_comment_is_appended():
    src = "class W:\n    def open(self):\n        plot = make()\n"
    out = promote.apply(src, "plot", comment="Phase-B: read by the foo method")
    assert "self._plot = plot   # Phase-B: read by the foo method" in out


def test_apply_many_plans_all_before_editing_and_inserts_bottom_up():
    src = textwrap.dedent('''\
        class W:
            def open(self):
                a = mk()
                b = mk(
                    1)
                use(a, b)
        ''')
    out = promote.apply_many(src, ["a", "b"])
    ast.parse(out)
    lines = [l.strip() for l in out.split("\n")]
    assert "self._a = a" in lines and "self._b = b" in lines
    # b's promotion must land after its closing paren, not before it
    assert lines.index("self._b = b") > lines.index("1)")


def test_apply_many_aborts_before_editing_if_any_name_is_unsafe():
    src = textwrap.dedent('''\
        class W:
            def open(self):
                a = mk()
                c = {}
                c = reset(c)
        ''')
    with pytest.raises(promote.PromotionUnsafe):
        promote.apply_many(src, ["a", "c"])


def test_scope_limits_the_rebind_check_to_the_builder():
    """A name bound once in `open()` may be an unrelated local elsewhere. Without `scope`, the tool sees a
    phantom rebind and refuses a safe promotion. (Found by replaying the real targeting_window.py.)"""
    src = textwrap.dedent('''\
        class W:
            def other(self):
                plot = something_else()
                return plot
            def open(self):
                plot = make()
                use(plot)
        ''')
    with pytest.raises(promote.PromotionUnsafe, match="rebound"):
        promote.apply(src, "plot")                       # module-wide: sees two bindings
    out = promote.apply(src, "plot", scope="open")       # scoped: sees one
    ast.parse(out)
    assert " " * 8 + "self._plot = plot" in out.split("\n")


def test_scope_names_a_missing_function_clearly():
    with pytest.raises(promote.PromotionUnsafe, match="no such function"):
        promote.apply("class W:\n    def open(self):\n        a = 1\n", "a", scope="build")
