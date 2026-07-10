"""Insert `self._x = x` promotions at a local's creation site, correctly, by construction.

Phase B needs a local bound inside `open()` to become an instance attribute so a converted method can
reach it, while the local survives for the closures not yet converted (the identity seam). The insertion
sounds trivial and is not: four separate hand-rolled attempts each broke on a different shape.

  * **Multi-line constructor** — `x = Foo(\\n    a,\\n    b)`. Insert after the LAST line, not the first,
    or the promotion lands inside the call. (First hit in B2.21.)
  * **Conditional binding** — `try: x = Foo() except: x = None`. Both branches bind it, so it is always
    defined; insert after the whole `Try`. If only one branch bound it, `self._x` would be an
    AttributeError that `test_self_attrs_exist` cannot see (it looks for a static assignment, and one
    exists). (B2.29.)
  * **Compound line** — `a = QWidget(); x = QVBoxLayout(a)`. `ast.Assign.col_offset` is the column of the
    statement *mid-line*, not the line's indent. (B2.31.)
  * **End-line indent** — for a multi-line constructor the last line is the closing paren, indented
    deeper than the statement. Taking the indent from there is a syntax error. (B2.36.)

The single rule that covers all four: **indent from the statement's FIRST line, insert after its LAST**,
where "the statement" means the enclosing `Try` if the binding is conditional. This module implements
exactly that, refuses anything it cannot prove safe, and is pinned by `src/test_promote.py`.
"""
import ast
import re


class PromotionUnsafe(AssertionError):
    pass


def _scope_node(tree, scope):
    """The FunctionDef named `scope` (the builder, normally ``open``), or the module."""
    if scope is None:
        return tree
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == scope:
            return n
    raise PromotionUnsafe(f"scope {scope!r}: no such function")


def _assign_nodes(root, name):
    """Every `name = ...` binding within `root`, in source order.

    Scoping matters. A name bound ONCE inside `open()` may also be an unrelated local in some other
    method — searching the whole module would then see a "rebind" that does not exist and refuse a safe
    promotion. Pass `scope="open"` so the rebind check asks the question that is actually being asked.
    """
    out = []
    for node in ast.walk(root):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name) and t.id == name:
                    out.append(node)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) \
                and node.target.id == name:
            out.append(node)
    return sorted(out, key=lambda n: n.lineno)


def _enclosing_try(tree, node):
    """The innermost `Try` that contains `node`, or None."""
    best = None
    for t in ast.walk(tree):
        if isinstance(t, ast.Try) and t.lineno <= node.lineno and node.end_lineno <= t.end_lineno:
            if best is None or t.lineno > best.lineno:
                best = t
    return best


def _branch_bindings(try_node, name):
    """Which of a Try's branches bind `name`: (body, handlers, orelse) -> set of branch labels."""
    def binds(stmts):
        return any(isinstance(n, ast.Assign)
                   and any(isinstance(t, ast.Name) and t.id == name for t in n.targets)
                   for s in stmts for n in ast.walk(s))
    got = set()
    if binds(try_node.body):
        got.add("try")
    if all(binds(h.body) for h in try_node.handlers) and try_node.handlers:
        got.add("handlers")
    if try_node.orelse and binds(try_node.orelse):
        got.add("orelse")
    return got


def plan(src, name, attr=None, scope=None):
    """Return (insert_after_line, indent, text) for promoting `name`, or raise PromotionUnsafe.

    `insert_after_line` is 1-based: the new line goes immediately after it.
    """
    attr = attr or ("self." + (name if name.startswith("_") else "_" + name))
    tree = ast.parse(src)
    lines = src.split("\n")

    binds = _assign_nodes(_scope_node(tree, scope), name)
    if not binds:
        raise PromotionUnsafe(f"{name}: no assignment found"
                              + (f" in scope {scope!r}" if scope else ""))

    node = binds[0]
    tnode = _enclosing_try(tree, node)
    if tnode is not None:
        got = _branch_bindings(tnode, name)
        if "try" not in got or "handlers" not in got:
            raise PromotionUnsafe(
                f"{name}: bound inside a try/except but NOT on every path ({sorted(got) or 'none'}). "
                f"Promoting it would leave `{attr}` undefined when that path runs — an AttributeError "
                f"`test_self_attrs_exist` cannot catch, because a static assignment still exists.")
        stmt_first, stmt_last = tnode.lineno, tnode.end_lineno
    else:
        if len(binds) > 1:
            raise PromotionUnsafe(
                f"{name}: rebound {len(binds)} times (lines {[b.lineno for b in binds]}). The identity "
                f"seam only holds for a single binding mutated in place; a rebind would silently detach "
                f"`{attr}` from the local.")
        stmt_first, stmt_last = node.lineno, node.end_lineno

    indent = re.match(r"^(\s*)", lines[stmt_first - 1]).group(1)   # FIRST line's indent
    return stmt_last, indent, f"{indent}{attr} = {name}"


def apply(src, name, attr=None, comment="", scope=None):
    """Return `src` with the promotion inserted. Raises PromotionUnsafe if it cannot be proved safe."""
    after, _indent, text = plan(src, name, attr, scope)
    if comment:
        text += f"   # {comment}"
    lines = src.split("\n")
    lines.insert(after, text)
    out = "\n".join(lines)
    ast.parse(out)          # never hand back something that does not parse
    return out


def apply_many(src, names, comment="", scope=None):
    """Promote several names. Plans them ALL first (so one unsafe name aborts before any edit), then
    inserts bottom-up so earlier line numbers stay valid."""
    plans = []
    for n in names:
        after, indent, text = plan(src, n if isinstance(n, str) else n[0],
                                   None if isinstance(n, str) else n[1], scope)
        plans.append((after, text))
    lines = src.split("\n")
    for after, text in sorted(plans, key=lambda p: -p[0]):
        lines.insert(after, text + (f"   # {comment}" if comment else ""))
    out = "\n".join(lines)
    ast.parse(out)
    return out
