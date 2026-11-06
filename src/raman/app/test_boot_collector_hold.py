"""The boot starts its scikit-learn pre-warm through :func:`raman.core.collector_hold.start_import_thread`.

A plain ``threading.Thread`` here is what crashed 3 of 812 hidden boots on CPython 3.14.3 (python314.dll+0xf9f99):
the incremental collector ran on the importing thread while the GUI thread built the plate's plot widgets. The
guard itself is pinned in ``raman/core/test_collector_hold.py``; this pins that ``main()`` uses it.
"""
import ast
import inspect
import textwrap

from raman.app import napari_explorer as ne


def test_main_starts_the_prewarm_through_the_collector_hold():
    src = " ".join(inspect.getsource(ne.main).split())
    assert ('_collector_hold.start_import_thread(_prewarm_analysis_imports, name="prewarm-analysis-imports")'
            in src)
    assert "Thread(target=_prewarm_analysis_imports" not in src


def test_main_skips_the_prewarm_if_its_thread_cannot_start():
    # Thread.start can fail ("can't start new thread"); the boot goes on without the pre-warm, as it did before.
    tree = ast.parse(textwrap.dedent(inspect.getsource(ne.main)))
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "start_import_thread"]
    assert len(calls) == 1
    node = calls[0]
    while node in parent and not isinstance(node, ast.Try):
        node = parent[node]
    assert isinstance(node, ast.Try), "main() calls start_import_thread outside any try"
    assert any(calls[0] in set(ast.walk(stmt)) for stmt in node.body)
    assert any(h.type is None or (isinstance(h.type, ast.Name) and h.type.id in ("Exception", "BaseException"))
               for h in node.handlers)


def test_the_prewarm_still_imports_the_analysis_modules_and_never_raises(monkeypatch):
    import builtins
    asked = []
    real_import = builtins.__import__

    def _import(name, *args, **kwargs):
        if name.startswith("sklearn"):
            asked.append(name)
            raise ImportError("not here")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _import)
    ne._prewarm_analysis_imports()          # an import that fails is logged, never raised
    assert asked == ["sklearn.decomposition"]
