"""Static contract guard: no production module still reads the single-image fluorescence model.

Per-colour fluorescence (design 2026-09-14) replaced ONE fluorescence stack with three colour records.
The old model's spellings are where a silent wrong-data bug would come back: a reader of
``fl["stack"]`` sees nothing (and draws or measures nothing) once colours exist, a reader of the
removed ``fl_capture_field`` key re-opens the verified cross-well leak, and a surviving call to a
removed single-image method is dead code that a later edit could revive against the new state.

Comments and docstrings are blanked before scanning, so prose about the old model is allowed; string
literals that are code are still scanned. Three functions are allowed to read the legacy shapes, each
for a stated reason, and each must still exist.
"""
import ast
import io
import os
import re
import tokenize

HERE = os.path.dirname(os.path.abspath(__file__))
PACKAGE = os.path.join(HERE, "raman")

_KEYS = r"(?:stack|path|orig_name|rot|offset|channel_names)"
LEGACY_PATTERNS = {
    "fl dict subscript": re.compile(r"\b_?fld?\s*\[\s*[\"']" + _KEYS + r"[\"']\s*\]"),
    "fl dict get": re.compile(r"\b_?fld?\s*\.get\(\s*[\"']" + _KEYS + r"[\"']"),
    "state fl chained": re.compile(
        r"\[\s*[\"']fl[\"']\s*\]\s*(?:\[\s*|\.get\(\s*)[\"']" + _KEYS + r"[\"']"),
    "get fl chained": re.compile(
        r"\.get\(\s*[\"']fl[\"']\s*\)\s*or\s*\{\s*\}\s*\)\s*(?:\[\s*|\.get\(\s*)[\"']" + _KEYS
        + r"[\"']"),
    "runtime key": re.compile(r"\b(?:fl_capture_field|fl_base_levels)\b"),
    "removed member": re.compile(
        r"\b(?:_fl_item|_fl_detail|_tgl_fl|_fl_color_combo|_apply_fl_loaded|_show_fl_image"
        r"|_remove_fl|_load_fl_async|_on_load_fl)\b"),
}

#: Functions allowed to read the legacy shapes, with the reason each is allowed.
ALLOWED_FUNCTIONS = {
    "_read_fl_arrays": "the legacy per-pixel max loader, kept only for legacy inputs so their numbers "
                       "reproduce: a channel migrated from a schema 3 session (design §5.1) and a "
                       "never-saved well whose source names one legacy fl file (well_swap)",
    "_read_fl_channel_legacy": "wraps _read_fl_arrays for those legacy inputs and reads its result",
    "migrate_v3_fluorescence": "reads the schema 3 single-image block it migrates (design §6.2)",
}


def _production_modules():
    for root, _dirs, files in os.walk(PACKAGE):
        for name in sorted(files):
            if name.endswith(".py") and not name.startswith("test_") and name != "conftest.py":
                yield os.path.join(root, name)


def _docstring_starts(tree, lines):
    """(line, character column) where each module/class/function docstring token starts."""
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)):
                const = body[0].value
                line = lines[const.lineno - 1]
                col = len(line.encode("utf-8")[:const.col_offset].decode("utf-8", errors="ignore"))
                out.add((const.lineno, col))
    return out


def _code_only(text):
    """``text`` with every comment and docstring replaced by spaces; line structure kept."""
    tree = ast.parse(text)
    lines = text.splitlines(keepends=True)
    docs = _docstring_starts(tree, lines)
    rows = [list(line) for line in lines]
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if not (tok.type == tokenize.COMMENT or (tok.type == tokenize.STRING and tok.start in docs)):
            continue
        (sr, sc), (er, ec) = tok.start, tok.end
        for r in range(sr, er + 1):
            row = rows[r - 1]
            c0 = sc if r == sr else 0
            c1 = ec if r == er else len(row)
            for c in range(c0, min(c1, len(row))):
                if row[c] not in "\r\n":
                    row[c] = " "
    return "".join("".join(row) for row in rows)


def _findings_in(text, rel):
    code = _code_only(text)
    tree = ast.parse(text)
    spans = [(n.lineno, n.end_lineno, n.name) for n in ast.walk(tree)
             if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    source_lines = text.splitlines()
    found = []
    for label, pattern in LEGACY_PATTERNS.items():
        for match in pattern.finditer(code):
            line = code.count("\n", 0, match.start()) + 1
            enclosing = {name for start, end, name in spans if start <= line <= end}
            if enclosing & set(ALLOWED_FUNCTIONS):
                continue
            found.append(f"{rel}:{line} [{label}] {source_lines[line - 1].strip()}")
    return found


def test_the_patterns_catch_every_legacy_spelling_and_no_new_one():
    """Run FIRST. An empty scan proves nothing until each pattern is shown to catch the real legacy
    spellings (taken from HEAD before per-colour channels) and to pass the new model's spellings."""
    legacy = [
        'stack = self._state["fl"]["stack"]',
        '_fl_stack = self._state["fl"].get("stack")',
        'rot=int((self._state.get("fl") or {}).get("rot", 0)),',
        'fl_stack = (st.get("fl") or {}).get("stack")',
        '_fld["offset"] = [0, 0]',
        '_fl["orig_name"] = None',
        'for _i, _nm in enumerate(_fl.get("channel_names") or []):',
        'if not isinstance(fl, dict) or fl.get("stack") is None:',
        'path = self._state["fl"]["path"]',
        'state["fl_capture_field"] = field',
        'self._state.get("fl_base_levels")',
        'self._fl_item.setImage(img)',
        'self._fl_detail.clear()',
        'self._tgl_fl.setChecked(True)',
        'self._fl_color_combo.currentData()',
        'self._apply_fl_loaded(res)',
        'self._show_fl_image()',
        'self._remove_fl()',
        'self._load_fl_async(path)',
        'btn.clicked.connect(self._on_load_fl)',
    ]
    modern = [
        'plane = fl_slots.plane(fl, cid)',
        'rot = rec.get("rot")',
        'offset = entry.get("offset")',
        'stack = res["stack"]',
        '_fl_rot = int(_flm.get("rot", 0))',
        'self._fl_items[cid].setImage(img)',
        'self._fl_details[cid].clear()',
        'self._tgl_fl_channels[cid].setChecked(True)',
        'self._apply_fl_channel_loaded(res, cid)',
        'self._show_fl_channel(cid)',
        'self._remove_fl_channel(cid)',
        'self._load_fl_channel_async(path, cid)',
        'self._on_load_fl_channel(cid)',
        'self._composite_fl_detail(cid)',
        'entries = manifest["fluorescence_channels"]',
        'path = ch["path"]',
        'records = fl["channels"]',
        'prov = fl.get("readout_flatfield")',
        'capture_field = channel.get("capture_field")',
    ]
    for line in legacy:
        assert any(p.search(line) for p in LEGACY_PATTERNS.values()), f"not caught: {line}"
    for line in modern:
        hits = [label for label, p in LEGACY_PATTERNS.items() if p.search(line)]
        assert not hits, f"a new-model spelling was flagged ({hits}): {line}"


def test_comments_and_docstrings_are_not_code():
    src = ('"""Module doc: self._remove_fl() used to live here."""\n'
           'def f():\n'
           '    """Was self._state["fl"]["stack"] once."""\n'
           '    x = 1  # used to call self._show_fl_image()\n'
           '    return "self._tgl_fl"\n')
    code = _code_only(src)
    assert code.count("\n") == src.count("\n"), "line numbers must survive"
    assert "_remove_fl" not in code and '["stack"]' not in code and "_show_fl_image" not in code
    assert '"self._tgl_fl"' in code, "a string literal that is CODE is still scanned"
    assert _findings_in(src, "probe.py") == ["probe.py:5 [removed member] return \"self._tgl_fl\""]


def test_an_allowlisted_function_may_read_the_legacy_shape_and_nothing_else_may():
    src = ('def _read_fl_arrays(path):\n'
           '    fl = {}\n'
           '    return fl["stack"]\n'
           'def other():\n'
           '    fl = {}\n'
           '    return fl["stack"]\n')
    assert _findings_in(src, "probe.py") == ['probe.py:6 [fl dict subscript] return fl["stack"]']


def test_the_scan_reads_the_real_package():
    rels = {os.path.relpath(p, HERE).replace(os.sep, "/") for p in _production_modules()}
    assert "raman/session/well_view.py" in rels and "raman/targeting/targeting_display.py" in rels
    assert "raman/app/gui_flows.py" in rels, "harness modules are production code for this guard"
    assert not any(os.path.basename(r).startswith("test_") for r in rels)
    assert len(rels) > 100, len(rels)


def test_every_allowlisted_function_still_exists():
    defined = set()
    for path in _production_modules():
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        defined |= {n.name for n in ast.walk(tree)
                    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    stale = sorted(set(ALLOWED_FUNCTIONS) - defined)
    assert not stale, f"allowlisted function(s) no longer exist, remove them: {stale}"


def test_no_production_module_reads_the_single_image_fluorescence_model():
    findings = []
    for path in _production_modules():
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        findings += _findings_in(text, os.path.relpath(path, HERE).replace(os.sep, "/"))
    assert not findings, (
        "production code still reads the single-image fluorescence model (per-colour design "
        "2026-09-14). Convert each site to the fl_slots channel records; do not widen the "
        "allowlist:\n  " + "\n  ".join(findings))
