"""Convert one open()-nested closure in targeting_window.py into a TargetingWindow method.

All transforms are tokenize/ast-based, so comments & string literals are never touched.
Flow: dedent the closure to a 0-indent function -> add `self` -> rewrite bare NAME tokens
(_state -> self._state, plus any given) -> inject module imports after the docstring ->
re-indent by 4 into a method -> delete the closure -> insert method before `def open` ->
globally rewire `NAME(` call sites to `self.NAME(`.
"""
import io, tokenize, ast, textwrap

PATH = "src/targeting_window.py"      # default target; override per call with convert(..., path=...)

# The three god-methods this repo has to decompose all share one shape: a class whose `open()`/`main()`
# builder nests the closures at 8 spaces. Nothing here is specific to targeting_window any more —
# explore_window.ExploreWindow.open and napari_explorer.main have the same shape, and the tool is now
# pointed at a file rather than assuming one.
BUILDER_ANCHOR = "    def open(self):"


def _read(path=None):
    return open(path or PATH, encoding="utf-8").read()


def _write(s, path=None):
    open(path or PATH, "w", encoding="utf-8", newline="\n").write(s)

def _span(lines, name):
    sig = f"        def {name}("
    starts = [i for i, l in enumerate(lines) if l.startswith(sig)]
    assert len(starts) == 1, f"{name}: expected 1 closure def, got {len(starts)}"
    s = starts[0]; j = s + 1
    while j < len(lines):
        t = lines[j]
        if t.strip() and (len(t) - len(t.lstrip())) <= 8: break
        j += 1
    return s, j

def _rewrite_names(func_src, rewrites):
    toks = list(tokenize.generate_tokens(io.StringIO(func_src).readline))
    edits = []
    for i, t in enumerate(toks):
        if t.type == tokenize.NAME and t.string in rewrites:
            prev = toks[i-1]
            if prev.type == tokenize.OP and prev.string == ".": continue
            if prev.type == tokenize.NAME and prev.string == "def": continue
            edits.append((t.start[0], t.start[1], t.string, rewrites[t.string]))
    bl = func_src.split("\n")
    for row, col, old, new in sorted(edits, key=lambda e: (-e[0], -e[1])):
        l = bl[row-1]
        assert l[col:col+len(old)] == old, f"{row}:{col} {l[col:col+len(old)]!r}!={old!r}"
        bl[row-1] = l[:col] + new + l[col+len(old):]
    return "\n".join(bl)

def convert(name, rewrites=None, imports=None, dry_run=False, verify=True,
            path=None, anchor=None):
    rewrites = {"_state": "self._state", **(rewrites or {})}
    imports = imports or []
    path = path or PATH
    anchor = anchor or BUILDER_ANCHOR
    # Snapshot the baseline HERE, immediately before this conversion's own edit. That is what makes the
    # body-identity check exact: the snapshot already contains every earlier conversion's rewrites and
    # none of this one's. Hand-reconstructing that map got the check wrong three times in Phase B.
    before_src = _read(path)
    src = _read(path); lines = src.split("\n")
    s, j = _span(lines, name)
    func = textwrap.dedent("\n".join(lines[s:j]))          # 0-indent function
    fl = func.split("\n")
    assert fl[0].startswith(f"def {name}("), fl[0]
    fl[0] = (fl[0].replace(f"def {name}(", f"def {name}(self", 1) if fl[0].rstrip().endswith("():")
             else fl[0].replace(f"def {name}(", f"def {name}(self, ", 1))
    func = _rewrite_names("\n".join(fl), rewrites)
    if imports:
        m = ast.parse(func); fn = m.body[0]
        has_doc = (fn.body and isinstance(fn.body[0], ast.Expr)
                   and isinstance(getattr(fn.body[0], "value", None), ast.Constant)
                   and isinstance(fn.body[0].value.value, str))
        ins = fn.body[0].end_lineno if has_doc else fn.body[0].lineno - 1
        fl = func.split("\n")
        for k, imp in enumerate(imports):
            fl.insert(ins + k, "    " + imp)
        func = "\n".join(fl)
    method = "\n".join(("    " + l) if l.strip() else l for l in func.split("\n"))

    if dry_run:
        print(f"----- METHOD {name} -----\n{method}\n"); return

    del lines[s:j]
    src2 = "\n".join(lines)
    assert src2.count(anchor) == 1, f"{path}: builder anchor {anchor!r} not found exactly once"
    src2 = src2.replace(anchor, method + "\n\n" + anchor, 1)
    # rewire EVERY external reference to the closure name -> self.NAME (a unique closure name
    # always means the closure, whether called `NAME(` or passed by value `= NAME`; the latter
    # happens e.g. when a closure is registered in an ops-dict). Skip attribute access (`.NAME`)
    # and the method def line (`def NAME`).
    toks = list(tokenize.generate_tokens(io.StringIO(src2).readline))
    edits = []
    for i, t in enumerate(toks):
        if t.type == tokenize.NAME and t.string == name:
            prev = toks[i-1]
            if prev.type == tokenize.OP and prev.string == ".": continue
            if prev.type == tokenize.NAME and prev.string == "def": continue
            edits.append((t.start[0], t.start[1]))
    sl = src2.split("\n")
    for row, col in sorted(edits, key=lambda e: (-e[0], -e[1])):
        l = sl[row-1]; assert l[col:col+len(name)] == name
        sl[row-1] = l[:col] + "self." + name + l[col+len(name):]
    _write("\n".join(sl), path)
    if verify:
        # Prove the method body is AST-identical to the closure, using THIS conversion's own rewrites
        # and injected imports. Raises BodyDiffers (leaving the edit on disk to inspect) if not.
        import body_identity as _bi
        _bi.assert_body_identical(before_src, _read(path), name, rewrites, imports)
        print(f"converted {name}: {len(edits)} call site(s) rewired  [body-identity PROVED]")
        return
    print(f"converted {name}: {len(edits)} call site(s) rewired")

if __name__ == "__main__":
    import sys
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    tgt = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--file=")), None)
    convert(args[0], dry_run="--dry" in sys.argv, path=tgt)
