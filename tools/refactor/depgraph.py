"""Transitive dependency closure for converting a target closure to a method.
A closure C can become a method only once every closure it calls is also a method
(a method can't see open()'s local closures) and every non-closure local it reads
is promoted to an instance attribute (or imported inside the method).
"""
import symtable, ast

src = open("src/targeting_window.py", encoding="utf-8").read()
top = symtable.symtable(src, "x", "exec")
def find(s, n):
    for c in s.get_children():
        if c.get_name() == n: return c
        r = find(c, n)
        if r: return r
ofn = next(c for c in find(top, "TargetingWindow").get_children() if c.get_name() == "open")

# direct-child closures of open()
child = {c.get_name(): c for c in ofn.get_children() if c.get_type() == "function"}
# sizes via ast
t = ast.parse(src)
openfn = next(n for n in ast.walk(t) if isinstance(n, ast.FunctionDef) and n.name == "open")
sizes = {}
for n in openfn.body:
    if isinstance(n, ast.FunctionDef):
        sizes[n.name] = n.end_lineno - n.lineno + 1

def frees(name):
    return set(s.get_name() for s in child[name].get_symbols() if s.is_free()) - {"_state", "self"}

def closure_deps(name):        # free vars that are themselves open() closures
    return {f for f in frees(name) if f in child}
def nonclosure_deps(name):     # widgets / modules / mutable locals to promote or import
    return {f for f in frees(name) if f not in child}

def transitive(target):
    seen, stack = set(), [target]
    while stack:
        c = stack.pop()
        if c in seen: continue
        seen.add(c)
        stack.extend(closure_deps(c) - seen)
    return seen

for target in ["_on_segment_mosaic", "_compute_band_plan"]:
    cl = transitive(target)
    promote = set()
    for c in cl:
        promote |= nonclosure_deps(c)
    print(f"\n=== {target} ({sizes.get(target,'?')} lines) ===")
    print(f"closures that must become methods ({len(cl)}):")
    for c in sorted(cl, key=lambda x: -sizes.get(x, 0)):
        print(f"   {sizes.get(c,'?'):4} L  {c:32s} closure-deps={sorted(closure_deps(c))}")
    print(f"non-closure locals to promote-to-attr / import ({len(promote)}):")
    print("   ", sorted(promote))
