"""Prove a converted METHOD's body is AST-identical to the CLOSURE it replaced.

This exists because the check kept being got wrong by hand. Three separate times during Phase B the
comparison reported a difference that was an artefact of the *checker*, not of the code:

  * the un-promote map omitted `_state` (which `convert()` always rewrites);
  * it un-promoted a name that the PREVIOUS increment had already `self.`-prefixed in the baseline;
  * it forgot that a docstring's continuation lines necessarily re-indent when a closure at 8 spaces
    becomes a method at 4.

Every one of those is avoidable, because `convert()` knows exactly what it rewrote. So the check lives
here and takes the converter's own `rewrites` / `imports`, and `convert()` snapshots the source
IMMEDIATELY before its own edit — which means the baseline already contains every earlier increment's
rewrites and none of this one's. Nothing is reconstructed by hand.

What it proves: after mapping `self._x` back to `x` for exactly the names this conversion rewrote,
removing exactly the imports this conversion injected, dropping the added `self` parameter, and
normalizing docstring whitespace, the two function bodies have identical ASTs. That is a real guarantee —
no statement, constant, operator or branch changed — and it is silent about widget BINDING, which needs a
runtime fingerprint instead (see the `save_session` / `compute_readouts` golden scenarios).
"""
import ast


class BodyDiffers(AssertionError):
    pass


def _find(src, name, want_self):
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            has_self = bool(node.args.args) and node.args.args[0].arg == "self"
            if has_self == want_self:
                return node
    raise BodyDiffers(f"{name}: no {'method' if want_self else 'closure'} form found")


def _invert(rewrites):
    """{'pxsz_spin': 'self._pxsz_spin'} -> {'_pxsz_spin': 'pxsz_spin'}; ignores non-self targets."""
    back = {}
    for bare, target in rewrites.items():
        if target.startswith("self."):
            back[target[len("self."):]] = bare
    return back


def _parse_imports(imports):
    """['import numpy as _np', 'from qtpy.QtCore import Qt'] -> AST-comparable identities."""
    plain, froms = set(), set()
    for stmt in imports:
        node = ast.parse(stmt).body[0]
        if isinstance(node, ast.Import):
            plain.update((a.name, a.asname) for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            froms.update((node.module, a.name, a.asname) for a in node.names)
    return plain, froms


def _normalize_docstrings(fn):
    """Collapse whitespace in EVERY docstring in the subtree, not just the outermost.

    A closure at 8 spaces becomes a method at 4, so its docstring's continuation lines re-indent — and
    so do those of any function or class nested INSIDE it. Missing the nested ones made the checker
    report a difference where the code was identical (caught on `_rebuild_landmark_table`, which nests
    a documented per-row handler).
    """
    for node in ast.walk(fn):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Module)):
            continue
        body = node.body
        if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)):
            body[0].value.value = " ".join(body[0].value.value.split())
    return fn


def assert_body_identical(before_src, after_src, name, rewrites, imports):
    """Raise BodyDiffers unless the method in `after_src` has the closure's body from `before_src`."""
    back = _invert(rewrites)
    plain, froms = _parse_imports(imports or [])

    class Unpromote(ast.NodeTransformer):
        def visit_Attribute(self, node):
            self.generic_visit(node)
            if (isinstance(node.value, ast.Name) and node.value.id == "self"
                    and node.attr in back):
                return ast.copy_location(ast.Name(id=back[node.attr], ctx=node.ctx), node)
            return node

    class DropInjected(ast.NodeTransformer):
        def visit_Import(self, node):
            return None if any((a.name, a.asname) in plain for a in node.names) else node

        def visit_ImportFrom(self, node):
            return None if any((node.module, a.name, a.asname) in froms for a in node.names) else node

    closure = _normalize_docstrings(_find(before_src, name, want_self=False))
    method = _normalize_docstrings(DropInjected().visit(Unpromote().visit(
        _find(after_src, name, want_self=True))))
    method.args.args = method.args.args[1:]              # drop the `self` the converter added

    want, got = ast.dump(closure), ast.dump(method)
    if want != got:
        import difflib
        diff = [l for l in difflib.unified_diff(want.replace(",", ",\n").split("\n"),
                                                got.replace(",", ",\n").split("\n"), lineterm="")
                if l.startswith(("+", "-")) and not l.startswith(("+++", "---"))]
        raise BodyDiffers(f"{name}: converted body is NOT identical to the closure.\n"
                          + "\n".join("  " + d.strip() for d in diff[:20]))
    return True
