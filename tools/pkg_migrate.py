"""Flat src/ -> raman/ package migration (git mv plan + alias-preserving import rewrite).

Behaviour-preserving reorganization. This script performs ONLY the mechanical parts:
  (1) git mv the 87 source modules into src/raman/<pkg>/ per tools/pkg_map.json,
  (2) git mv per-module UNIT tests alongside their module; cross-cutting/meta/golden/
      tooling tests stay at src/ root (STAY_AT_ROOT below),
  (3) add __init__.py for the package + sub-packages,
  (4) rewrite intra-repo imports LINE-ANCHORED (only the module-name token on the import
      line changes; every other byte — function bodies, multi-line import continuations —
      is preserved):
        import X            -> from raman.<pkg> import X
        import X as Y        -> from raman.<pkg> import X as Y
        from X import a, b   -> from raman.<pkg>.X import a, b   (only 'X' on line 1 changes)

Curated NON-mechanical fixes (repo-root __file__ depth, entry points, guard globs, launch
scripts, pyproject, CI) are applied by hand — see docs/planning/package_migration_handoff.md
and the migration commit. This script is deliberately conservative and asserts loudly:
it verifies the map covers every module exactly once and that NO bare intra-repo import
survives the rewrite.

Usage:
    python tools/pkg_migrate.py --plan     # print moves + rewrite preview, touch nothing
    python tools/pkg_migrate.py --apply    # git mv + inits + rewrite (run once, on a branch)
    python tools/pkg_migrate.py --check     # assert no bare intra-repo import remains anywhere
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
MAP = json.loads((ROOT / "tools" / "pkg_map.json").read_text(encoding="utf-8"))
MOD2PKG: dict[str, str] = MAP["module_to_pkg"]
SRCMODS = set(MOD2PKG)
PKGS = ["core", "session", "imaging", "analysis", "targeting", "app"]

# Tests that DO NOT co-locate: they scan the whole tree, reference repo-root/configs/tools/
# testdata paths, test the refactor tooling, or boot the whole app (the GUI golden). Keeping
# them at src/ root keeps their dirname(__file__)-relative paths correct and the 8-min golden
# gate maximally stable. (conftest.py is pytest config, also stays.)
STAY_AT_ROOT = {
    "conftest",
    "test_gui_golden",             # the golden; gui_golden/ data stays at src/ too
    "test_codebase_metrics",       # scans src tree -> glob repointed to raman/**
    "test_no_dangling_globals",    # scans src tree -> glob repointed
    "test_no_bare_prints",         # scans src tree -> glob repointed
    "test_self_attrs_exist",       # scans src tree -> glob repointed
    "test_analysis_seed",          # opens specific module files across the tree
    "test_band_load_wiring",       # globs targeting_*.py family
    "test_display_restore",        # globs targeting_*.py family
    "test_band_fixture",           # repo-relative fixture path
    "test_body_identity",          # tests tools/refactor tooling (repo-relative)
    "test_convert_closure",        # tests tools/refactor tooling
    "test_promote",                # tests tools/refactor tooling
    "test_app_config",             # repo/configs/config.yaml path
    "test_numba_no_colorama",      # subprocess boot of the app (cwd=src root)
    "test_targeting_docks",        # repo/configs path + GUI boot
    "test_targeting_integration",  # PROJECT_ROOT (repo) + data
    "test_capture_guard",          # cross-cutting guard on the app capture mechanism
}

# Co-located tests whose stem is NOT itself a module name -> explicit package.
CO_LOCATE_OVERRIDE = {
    "test_napari_explorer_helpers": "app",
    "test_session_scratch": "session",
    "test_targeting_window_helpers": "targeting",
}

# tools/ scripts that import repo modules (rewritten too). The two _smoke_* also need their
# sys.path repointed to ../src (handled by hand, not here).
TOOLS_FILES = [
    "tools/capture_focus.py", "tools/ingest.py", "tools/overlay.py",
    "tools/prove_float32_storage.py", "tools/render_bands.py",
    "tools/_smoke_focal_bands_ui.py", "tools/_smoke_register.py",
]


def _test_pkg(stem: str) -> str | None:
    if stem in CO_LOCATE_OVERRIDE:
        return CO_LOCATE_OVERRIDE[stem]
    mod = stem[len("test_"):] if stem.startswith("test_") else stem
    return MOD2PKG.get(mod)


def plan_moves() -> list[tuple[str, str]]:
    """(src_rel, dst_rel) git-mv pairs. Asserts full coverage."""
    # coverage: every source .py present maps once
    present = {p.stem for p in SRC.glob("*.py")
               if not (p.stem.startswith("test_") or p.stem == "conftest")}
    missing = SRCMODS - present
    extra = present - SRCMODS
    assert not missing, f"map references modules with no file: {sorted(missing)}"
    assert not extra, f"source files not in map: {sorted(extra)}"

    moves = []
    for m, pkg in sorted(MOD2PKG.items()):
        moves.append((f"src/{m}.py", f"src/raman/{pkg}/{m}.py"))

    for p in sorted(SRC.glob("test_*.py")):
        stem = p.stem
        if stem in STAY_AT_ROOT:
            continue
        pkg = _test_pkg(stem)
        assert pkg, f"co-located test {stem} has no target package (add to STAY_AT_ROOT or override)"
        moves.append((f"src/{stem}.py", f"src/raman/{pkg}/{stem}.py"))

    # co-located test data (test_pointlist_results -> session)
    if (SRC / "testdata").is_dir():
        moves.append(("src/testdata", "src/raman/session/testdata"))
    return moves


def init_files() -> list[str]:
    return [f"src/raman/__init__.py"] + [f"src/raman/{p}/__init__.py" for p in PKGS]


# --------------------------------------------------------------------------- rewrite
def _rewrite_text(text: str) -> tuple[str, list[str]]:
    """Return (new_text, notes). Only import-statement lines are edited, in place.

    Split on "\\n" (NOT str.splitlines, which also breaks on \\v/\\f/\\x85 that can appear
    inside string literals and would desync from ast line numbers). ast line k == lines[k-1];
    "\\n".join(...) is byte-lossless, so CRLF endings (the trailing "\\r" on each segment) and a
    missing final newline are preserved exactly."""
    tree = ast.parse(text)
    lines = text.split("\n")
    # collect (line_index, new_line) edits
    edits: dict[int, str] = {}
    notes: list[str] = []

    def edit_line(ln0: int, new: str, what: str):
        if ln0 in edits and edits[ln0] != new:
            raise RuntimeError(f"two import edits target line {ln0+1}: {what}")
        edits[ln0] = new

    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            if node.level != 0 or not node.module:
                continue
            if node.module not in SRCMODS:
                continue
            pkg = MOD2PKG[node.module]
            ln0 = node.lineno - 1
            old = edits.get(ln0, lines[ln0])
            new = re.sub(r"(^\s*from\s+)" + re.escape(node.module) + r"(\s+import\b)",
                         r"\1raman." + pkg + "." + node.module + r"\2", old, count=1)
            if new == old:
                raise RuntimeError(f"failed to rewrite 'from {node.module} import' on line {node.lineno}: {old!r}")
            edit_line(ln0, new, f"from {node.module}")
            notes.append(f"  L{node.lineno}: from {node.module} -> raman.{pkg}.{node.module}")
        elif isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in SRCMODS:
                    continue
                pkg = MOD2PKG[a.name]
                ln0 = node.lineno - 1
                old = edits.get(ln0, lines[ln0])
                # 'import NAME' or 'import NAME as Y' -> 'from raman.pkg import NAME[ as Y]'
                pat = r"(^\s*)import\s+" + re.escape(a.name) + r"\b"
                repl = r"\1from raman." + pkg + " import " + a.name
                new = re.sub(pat, repl, old, count=1)
                if new == old:
                    raise RuntimeError(f"failed to rewrite 'import {a.name}' on line {node.lineno}: {old!r}")
                edit_line(ln0, new, f"import {a.name}")
                notes.append(f"  L{node.lineno}: import {a.name} -> from raman.{pkg} import {a.name}")

    for ln0, new in edits.items():
        lines[ln0] = new
    return "\n".join(lines), notes


def rewrite_file(path: Path, dry: bool) -> list[str]:
    # newline="" => no CRLF<->LF translation on read OR write; bytes preserved exactly.
    with open(path, encoding="utf-8", newline="") as fh:
        text = fh.read()
    if not any(m in text for m in SRCMODS):
        return []
    new_text, notes = _rewrite_text(text)
    if new_text != text and not dry:
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(new_text)
    return notes


def rewrite_targets() -> list[Path]:
    """All .py that may contain intra-repo imports: everything under src/ + the tools list."""
    files = [p for p in SRC.glob("**/*.py") if "__pycache__" not in p.parts]
    files += [ROOT / t for t in TOOLS_FILES if (ROOT / t).exists()]
    return files


def check_no_bare_imports() -> list[str]:
    """Assert no `import <mod>` / `from <mod> import` for a repo module survives (dotted raman.* ok)."""
    offenders = []
    for path in rewrite_targets():
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as e:
            offenders.append(f"{path}: SYNTAX ERROR {e}")
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    if a.name in SRCMODS:
                        offenders.append(f"{path}:{node.lineno}: bare `import {a.name}`")
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module in SRCMODS:
                offenders.append(f"{path}:{node.lineno}: bare `from {node.module} import ...`")
    return offenders


# --------------------------------------------------------------------------- commands
def cmd_plan():
    moves = plan_moves()
    print(f"== MOVES ({len(moves)}) ==")
    for a, b in moves:
        print(f"  git mv {a}  ->  {b}")
    print(f"\n== __init__.py ({len(init_files())}) ==")
    for f in init_files():
        print(f"  + {f}")
    print("\n== REWRITE PREVIEW (import edits per file; content-only, pre-move) ==")
    total = 0
    for path in rewrite_targets():
        notes = rewrite_file(path, dry=True)
        if notes:
            total += len(notes)
            print(f"\n{path.relative_to(ROOT)}  ({len(notes)} edits)")
            for n in notes[:6]:
                print(n)
            if len(notes) > 6:
                print(f"  ... +{len(notes)-6} more")
    print(f"\nTOTAL import edits across {sum(1 for p in rewrite_targets() if rewrite_file(p, dry=True))} files: {total}")


def _git(*args):
    subprocess.run(["git", *args], cwd=ROOT, check=True)


def cmd_apply():
    moves = plan_moves()
    # 1) create package dirs + __init__.py
    for p in PKGS:
        (SRC / "raman" / p).mkdir(parents=True, exist_ok=True)
    for f in init_files():
        fp = ROOT / f
        if not fp.exists():
            fp.write_text("", encoding="utf-8")
    # 2) git mv
    for a, b in moves:
        _git("mv", a, b)
    # 3) stage inits
    _git("add", *init_files())
    # 4) rewrite imports at NEW locations
    total = 0
    for path in rewrite_targets():
        notes = rewrite_file(path, dry=False)
        total += len(notes)
    print(f"rewrote {total} import lines")
    # 5) completeness check
    off = check_no_bare_imports()
    if off:
        print("!! BARE IMPORTS REMAIN:")
        for o in off:
            print("  ", o)
        sys.exit(2)
    print("OK: no bare intra-repo import remains.")


def cmd_check():
    off = check_no_bare_imports()
    if off:
        print(f"!! {len(off)} bare intra-repo import(s) remain:")
        for o in off:
            print("  ", o)
        sys.exit(2)
    print("OK: no bare intra-repo import remains.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--plan", action="store_true")
    g.add_argument("--apply", action="store_true")
    g.add_argument("--check", action="store_true")
    args = ap.parse_args()
    if args.plan:
        cmd_plan()
    elif args.apply:
        cmd_apply()
    elif args.check:
        cmd_check()
