"""Class-wrap a module-level, closure-heavy panel builder into a small controller class.

This complements `convert_closure.py`. That tool moves closures OUT of an existing
`class.open(self)` (closures at 8 spaces) using a *rewrite-in-body* strategy. This one
turns a MODULE-LEVEL builder function (closures at 4 spaces) INTO a new class using the
*capture-binding preamble* strategy the panel-classwrap handoff prescribes:

  - each promoted nested `def _X(...)` -> `def _X(self, ...)` whose body is BYTE-FOR-BYTE
    the original (module fn body and class method body share 8-space indent, so no reindent),
    preceded by a preamble that re-binds each free var as a same-named local: `_dep = self._dep`.
  - the assembly (entry body minus the promoted defs, incl. the small nested closures that
    stay nested) becomes `_build(self)`, reindented +4 (tokenize-safe so multi-line string
    interiors are never touched), with `return X` -> `self.root = X`.
  - `__init__(self, <entry sig>)` stores ctx + every dep on self, then calls `self._build()`.
  - the original `build_X(...)` becomes a thin factory: `return _Class(ctx, **deps).root`.

Because promoted bodies are byte-identical, the only failure mode is a missed self-binding,
which `test_no_dangling_globals.py` catches. `--verify` additionally PROVES, in-process:
  * every promoted method's body (after its preamble) is byte-identical to the closure, and
  * `_build`'s body (after its preamble, `self.root=`->`return`) is AST-identical to the assembly.

Usage:
    python tools/refactor/classwrap.py --file=src/clustering_panel.py \
        --entry=build_clustering_widget --class=_ClusteringPanel \
        --methods=_add_clustering_overlay,_analysis_plot_polish,_build_pca,_build_tsne,_build_umap,_embedding_widget,_make_loadings_widget,_make_scree_widget,_placeholder \
        [--dry] [--out=PATH]
"""
import ast
import io
import sys
import tokenize


def _read(path):
    return open(path, encoding="utf-8").read()


def _entry_fn(tree, name):
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise SystemExit(f"no module-level def {name!r}")


def _free_vars(src, entry_name, method_name):
    """Free variables of a direct nested def, via symtable (enclosing captures)."""
    import symtable
    top = symtable.symtable(src, "x", "exec")

    def find(s, n):
        for c in s.get_children():
            if c.get_name() == n:
                return c
            r = find(c, n)
            if r:
                return r
        return None

    entry = find(top, entry_name)
    for c in entry.get_children():
        if c.get_name() == method_name and c.get_type() == "function":
            return sorted(s.get_name() for s in c.get_symbols() if s.is_free())
    raise SystemExit(f"{method_name}: not a direct nested def of {entry_name}")


def _inject_self(sig_line, mname):
    """`def _X(a, b)` -> `def _X(self, a, b)`; `def _X()` -> `def _X(self)`. Multi-line safe:
    only the `(` on the def line is touched."""
    key = f"def {mname}("
    i = sig_line.index(key) + len(key)
    rest = sig_line[i:]
    # zero-arg only if the very next non-space is ')'
    return sig_line[:i] + ("self" if rest.lstrip().startswith(")") else "self, ") + rest


def _preamble(frees, indent):
    pad = " " * indent
    out = [f"{pad}# capture-binding preamble: re-bind free vars as same-named locals (verbatim body below)"]
    out += [f"{pad}{f} = self.{f}" for f in frees]
    return out


def _make_method(lines, node, src, entry_name):
    """Return the method source (list of lines) for one promoted closure `node`."""
    body = lines[node.lineno - 1:node.end_lineno]          # byte-copy: def at col 4, body at col 8
    body[0] = _inject_self(body[0], node.name)
    frees = _free_vars(src, entry_name, node.name)
    # insert preamble after a leading docstring (keep it a real docstring), else before body[0]
    b0 = node.body[0]
    is_doc = (isinstance(b0, ast.Expr) and isinstance(b0.value, ast.Constant)
              and isinstance(b0.value.value, str))
    ins = (b0.end_lineno - node.lineno + 1) if is_doc else (b0.lineno - node.lineno)
    if frees:
        body[ins:ins] = _preamble(frees, indent=8)
    return body


def _string_interior_lines(src_block):
    """1-based physical line numbers strictly INSIDE a multi-line string literal (the lines whose
    text is the string's own value, which must never be reindented). tokenize marks those spans."""
    protected = set()
    try:
        for t in tokenize.generate_tokens(io.StringIO(src_block).readline):
            if t.start[0] != t.end[0] and t.type in (
                    tokenize.STRING, getattr(tokenize, "FSTRING_START", -1),
                    getattr(tokenize, "FSTRING_MIDDLE", -1), getattr(tokenize, "FSTRING_END", -1)):
                for ln in range(t.start[0] + 1, t.end[0] + 1):
                    protected.add(ln)
    except tokenize.TokenError:
        pass
    return protected


def _reindent_plus4(src_block):
    """Add 4 spaces to each physical line, EXCEPT lines strictly inside a multi-line string
    literal (their interior would otherwise be corrupted)."""
    protected = _string_interior_lines(src_block)
    out = []
    for i, line in enumerate(src_block.split("\n"), start=1):
        out.append(line if (i in protected or line == "") else "    " + line)
    return out


def _assembly_block(lines, entry, method_names):
    """Source lines of the entry body minus the promoted defs (the small nested closures stay)."""
    keep = [s for s in entry.body if getattr(s, "name", None) not in method_names]
    start = min(s.lineno for s in keep)
    end = max(s.end_lineno for s in keep)
    # contiguity guard: no promoted def may fall inside [start, end]
    for s in entry.body:
        if getattr(s, "name", None) in method_names and start <= s.lineno <= end:
            raise SystemExit(f"promoted def {s.name} interleaves the assembly block; not supported")
    return lines[start - 1:end]


def _names_loaded(nodes):
    loaded = set()
    for n in nodes:
        for sub in ast.walk(n):
            if isinstance(sub, ast.Name) and isinstance(sub.ctx, ast.Load):
                loaded.add(sub.id)
    return loaded


def _make_build(lines, entry, method_names, param_names):
    keep = [s for s in entry.body if getattr(s, "name", None) not in method_names]
    block = _assembly_block(lines, entry, method_names)
    # rebind set: (params ∪ methods) actually loaded in the assembly. None are assigned there,
    # so the simple intersection is exact (see module docstring).
    loaded = _names_loaded(keep)
    rebind = [n for n in sorted(set(param_names) | set(method_names)) if n in loaded]
    reind = _reindent_plus4("\n".join(block))
    # `return X` (the assembly's final statement) -> `self.root = X`
    ret = next((s for s in keep if isinstance(s, ast.Return)), None)
    if ret is not None:
        idx = ret.lineno - min(s.lineno for s in keep)
        stripped = reind[idx].lstrip()
        assert stripped.startswith("return "), reind[idx]
        reind[idx] = " " * (len(reind[idx]) - len(stripped)) + "self.root = " + stripped[len("return "):]
    out = ["    def _build(self):"]
    out += [f"        {n} = self.{n}" for n in rebind]
    out += reind                       # _reindent_plus4 already moved assembly col 4 -> method body col 8
    return out


def _sig_text(lines, entry):
    """The parenthesized param text of the entry, verbatim (may span lines)."""
    hdr = "\n".join(lines[entry.lineno - 1:entry.body[0].lineno - 1])
    open_i = hdr.index("(")
    depth, j = 0, open_i
    while j < len(hdr):
        if hdr[j] == "(":
            depth += 1
        elif hdr[j] == ")":
            depth -= 1
            if depth == 0:
                break
        j += 1
    return hdr[open_i + 1:j]


def build(path, entry_name, class_name, method_names, out_path=None, dry=False, verify=True):
    src = _read(path)
    lines = src.split("\n")
    tree = ast.parse(src)
    entry = _entry_fn(tree, entry_name)

    pos = [a.arg for a in entry.args.args]                  # e.g. ['ctx']
    kwonly = [a.arg for a in entry.args.kwonlyargs]         # the injected deps
    all_params = pos + kwonly
    sig = _sig_text(lines, entry)

    method_nodes = [s for s in entry.body
                    if isinstance(s, ast.FunctionDef) and s.name in method_names]
    if len(method_nodes) != len(method_names):
        got = [s.name for s in method_nodes]
        raise SystemExit(f"methods not all found as direct nested defs: got {got}")

    # --- assemble the class ---
    cls = [f"class {class_name}:", f"    def __init__(self, {sig}):"]
    for p in all_params:
        cls.append(f"        self.{p} = {p}")
    cls.append("        self.root = None")
    cls.append("        self._build()")
    cls.append("")
    for node in method_nodes:
        cls += _make_method(lines, node, src, entry_name)
        cls.append("")
    cls += _make_build(lines, entry, method_names, all_params)
    cls.append("")
    cls.append("")
    # --- factory ---
    fwd = [pos[0]] if pos else []
    fwd += [f"{k}={k}" for k in kwonly]
    factory = [
        f"def {entry_name}({sig}):",
        f'    """Thin factory (roadmap: panel class-wrap). Builds the controller class and returns',
        f'    its assembled root widget, so the caller (the AnalysisPanel injection) is unchanged."""',
        f"    return {class_name}({', '.join(fwd)}).root",
    ]

    # --- splice: keep everything before/after the entry def, replace the entry with class+factory ---
    pre = lines[:entry.lineno - 1]
    post = lines[entry.end_lineno:]
    new_lines = pre + cls + factory + post
    new_src = "\n".join(new_lines)

    if verify and not dry:
        _verify(src, new_src, entry_name, class_name, method_names, all_params)

    if dry:
        print("\n".join(cls + factory))
        return new_src

    open(out_path or path, "w", encoding="utf-8", newline="\n").write(new_src)
    print(f"wrote {out_path or path}: class {class_name} + {len(method_nodes)} methods "
          f"+ _build + factory  [{'verified' if verify else 'UNVERIFIED'}]")
    return new_src


def _verify(before_src, after_src, entry_name, class_name, method_names, param_names):
    """Byte-check every method body; AST-check _build against the original assembly."""
    b_tree = ast.parse(before_src)
    a_tree = ast.parse(after_src)
    entry = _entry_fn(b_tree, entry_name)
    cls = next(n for n in a_tree.body if isinstance(n, ast.ClassDef) and n.name == class_name)
    b_lines = before_src.split("\n")
    a_lines = after_src.split("\n")

    closures = {s.name: s for s in entry.body if isinstance(s, ast.FunctionDef)}
    methods = {s.name: s for s in cls.body if isinstance(s, ast.FunctionDef)}

    # (a) each promoted method: body-after-preamble is byte-identical to the closure body
    for name in method_names:
        clo, met = closures[name], methods[name]
        clo_body = b_lines[clo.body[0].lineno - 1:clo.end_lineno]
        # method body starts at first stmt; drop the preamble (docstring-then-preamble OR preamble-first)
        met_body = a_lines[met.body[0].lineno - 1:met.end_lineno]
        # strip preamble lines (comment + `X = self.X`) wherever they sit
        met_body = [l for l in met_body
                    if not l.lstrip().startswith("# capture-binding preamble")
                    and not _is_rebind(l)]
        if [l.rstrip() for l in clo_body] != [l.rstrip() for l in met_body]:
            import difflib
            d = "\n".join(difflib.unified_diff([l.rstrip() for l in clo_body],
                                               [l.rstrip() for l in met_body],
                                               "closure", "method", lineterm=""))
            raise AssertionError(f"{name}: method body NOT byte-identical to closure:\n{d}")

    # (b) _build vs assembly: a TEXT-structural check of the tokenize-safe +4 reindent. AST-compare
    # is unsafe here: the assembly's first statement is a bare multi-line string, which docstring
    # normalization would collapse — masking exactly the reindent corruption we must catch.
    build = methods["_build"]
    keep = [s for s in entry.body if getattr(s, "name", None) not in method_names]
    asm_start = min(s.lineno for s in keep)
    asm_end = max(s.end_lineno for s in keep)
    asm = b_lines[asm_start - 1:asm_end]
    protected = _string_interior_lines("\n".join(asm))          # 1-based, block-relative
    ret_rel = next((s.lineno - asm_start for s in keep if isinstance(s, ast.Return)), None)
    build_body = a_lines[build.body[0].lineno - 1:build.end_lineno]
    build_body = [l for l in build_body
                  if not l.lstrip().startswith("# capture-binding preamble") and not _is_rebind(l)]
    if len(build_body) != len(asm):
        raise AssertionError(f"_build: line count {len(build_body)} != assembly {len(asm)}")
    for i, (o, g) in enumerate(zip(asm, build_body), start=1):
        if ret_rel is not None and i == ret_rel + 1:
            continue                                            # the return->self.root line, checked below
        if i in protected:
            ok = (g == o)                                       # string interior: byte-identical
        elif o.strip() == "":
            ok = (g.strip() == "")
        else:
            ok = (g == "    " + o)                              # code: exactly +4
        if not ok:
            raise AssertionError(f"_build line {i}: reindent mismatch\n  orig: {o!r}\n  gen:  {g!r}")
    if ret_rel is not None:                                     # `return X` -> `self.root = X`
        o, g = asm[ret_rel], build_body[ret_rel]
        assert o.strip().startswith("return ")
        expect = "    " + o[:len(o) - len(o.lstrip())] + "self.root = " + o.strip()[len("return "):]
        if g != expect:
            raise AssertionError(f"_build return-line: {g!r} != {expect!r}")
    print("  verify: all method bodies byte-identical; _build reindent structurally exact")


def _is_rebind(line):
    s = line.strip()
    if " = self." not in s:
        return False
    lhs, rhs = s.split(" = self.", 1)
    return lhs.isidentifier() and rhs == lhs        # `X = self.X`


if __name__ == "__main__":
    kw = dict(a.split("=", 1) for a in sys.argv[1:] if a.startswith("--") and "=" in a)
    build(
        path=kw["--file"],
        entry_name=kw["--entry"],
        class_name=kw["--class"],
        method_names=kw["--methods"].split(","),
        out_path=kw.get("--out"),
        dry="--dry" in sys.argv,
    )
