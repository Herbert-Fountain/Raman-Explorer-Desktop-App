"""Static guard against two Python constructs that are legal, silent, and wrong.

A class body that defines the same method twice keeps only the SECOND; a dict literal that states the
same key twice keeps only the SECOND. Neither raises, warns or fails a test by itself. Both arrive the same
way here: two branches built in parallel worktrees each add their own version, and git merges them side by
side without a conflict. Found in one merge on 2026-09-21 in ``targeting_session``: two different
``_restore_image_scale`` methods (the second silently switched off re-deriving a wells scale on reopen) and
a session manifest with ``image_um_per_px`` / ``image_um_per_px_source`` twice (the second pair silently
overrode the first). Caught by luck — a test happened to probe one of them.

Property accessors (``@x.setter`` / ``@x.deleter``) and ``@overload`` legitimately repeat a name.
"""
import ast
import pathlib

_SRC = pathlib.Path(__file__).resolve().parent
_ALLOWED_REPEAT_DECORATORS = {"setter", "deleter", "getter", "overload"}


def _modules():
    for p in sorted(_SRC.rglob("*.py")):
        if p.name.startswith("test_") or "__pycache__" in p.parts:
            continue
        yield p, ast.parse(p.read_text(encoding="utf-8"), filename=str(p))


def _repeat_allowed(fn):
    for d in fn.decorator_list:
        name = d.attr if isinstance(d, ast.Attribute) else getattr(d, "id", None)
        if name in _ALLOWED_REPEAT_DECORATORS:
            return True
    return False


def test_no_class_defines_the_same_method_twice():
    found = []
    for p, tree in _modules():
        for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
            seen = {}
            for fn in cls.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) or _repeat_allowed(fn):
                    continue
                if fn.name in seen:
                    found.append(f"{p.relative_to(_SRC)}:{fn.lineno} {cls.name}.{fn.name} "
                                 f"(first at line {seen[fn.name]}; Python keeps only this one)")
                seen.setdefault(fn.name, fn.lineno)
    assert not found, "A method is defined twice in one class:\n  " + "\n  ".join(found)


def test_no_dict_literal_states_the_same_key_twice():
    found = []
    for p, tree in _modules():
        for d in (n for n in ast.walk(tree) if isinstance(n, ast.Dict)):
            seen = {}
            for k in d.keys:
                if isinstance(k, ast.Constant) and isinstance(k.value, (str, int)):
                    if k.value in seen:
                        found.append(f"{p.relative_to(_SRC)}:{k.lineno} key {k.value!r} "
                                     f"(first at line {seen[k.value]}; the later value silently wins)")
                    seen.setdefault(k.value, k.lineno)
    assert not found, "A dict literal states the same key twice:\n  " + "\n  ".join(found)
