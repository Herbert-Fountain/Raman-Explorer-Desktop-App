"""Pick the next Phase-B cluster to convert, data-driven.

A closure in open() can become a method only once every closure it *calls* is a method
and every non-closure local it reads is an instance attribute (or imported in-method).
This ranks the largest remaining closures by line-yield / conversion-cost, where
cost = (#closures in its transitive call-closure) + (#non-closure locals to promote/import).

Usage:
    python tools/refactor/depgraph.py            # rank the 12 biggest remaining closures
    python tools/refactor/depgraph.py NAME ...   # detail one or more named closures (leaf-first)
"""
import ast
import symtable
import sys

SRC = "src/targeting_window.py"


def _build():
    src = open(SRC, encoding="utf-8").read()
    top = symtable.symtable(src, "x", "exec")

    def find(s, n):
        for c in s.get_children():
            if c.get_name() == n:
                return c
            r = find(c, n)
            if r:
                return r
    cls = find(top, "TargetingWindow")
    ofn = next(c for c in cls.get_children() if c.get_name() == "open")
    child = {c.get_name(): c for c in ofn.get_children()
             if c.get_type() == "function" and c.get_name() != "lambda"}
    t = ast.parse(src)
    openfn = next(n for n in ast.walk(t) if isinstance(n, ast.FunctionDef) and n.name == "open")
    sizes = {n.name: n.end_lineno - n.lineno + 1 for n in openfn.body if isinstance(n, ast.FunctionDef)}
    return child, sizes


def _frees(child, n):
    return set(s.get_name() for s in child[n].get_symbols() if s.is_free()) - {"_state", "self"}


def _analyze(child, sizes, target):
    def transitive(t0):
        seen, stack = set(), [t0]
        while stack:
            c = stack.pop()
            if c in seen or c not in child:
                continue
            seen.add(c)
            stack.extend({f for f in _frees(child, c) if f in child} - seen)
        return seen
    cl = transitive(target)
    promote = set()
    for c in cl:
        promote |= (_frees(child, c) - set(child))
    lines = sum(sizes.get(c, 0) for c in cl)
    return cl, promote, lines


def rank(child, sizes, n=12):
    big = sorted(((sizes.get(nm, 0), nm) for nm in child), reverse=True)[:n]
    rows = []
    for _, tg in big:
        cl, promote, lines = _analyze(child, sizes, tg)
        cost = len(cl) + len(promote)
        rows.append((round(lines / max(cost, 1), 1), lines, len(cl), len(promote), tg))
    rows.sort(reverse=True)
    print("yield/cost | lines | #closures | #promotions | target")
    for r in rows:
        print(f"  {r[0]:6}   | {r[1]:4} | {r[2]:9} | {r[3]:11} | {r[4]}")


def detail(child, sizes, target):
    if target not in child:
        print(f"  {target}: not an open() closure (already a method, or misspelled)")
        return
    cl, promote, lines = _analyze(child, sizes, target)
    print(f"\n=== {target} ({sizes.get(target,'?')} lines · cluster {lines} lines) ===")
    print(f"closures that must become methods, leaf-first ({len(cl)}):")
    for c in sorted(cl, key=lambda x: sizes.get(x, 0)):
        deps = sorted(f for f in _frees(child, c) if f in child)
        print(f"   {sizes.get(c,'?'):4} L  {c:32s} closure-deps={deps}")
    print(f"non-closure locals to promote-to-attr / import ({len(promote)}):")
    print("   ", sorted(promote))


if __name__ == "__main__":
    child, sizes = _build()
    if len(sys.argv) > 1:
        for tg in sys.argv[1:]:
            detail(child, sizes, tg)
    else:
        rank(child, sizes)
