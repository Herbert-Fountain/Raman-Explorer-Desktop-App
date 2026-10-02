"""No class assigns ``self.<name>`` where ``<name>`` is one of its own methods.

An instance attribute hides a method of the same name for the rest of the object's life. The Explore window's
histogram branch did exactly that (``self._brush = pg.mkBrush(...)`` over ``def _brush``, introduced by the
2026-07-12 closure-to-method conversion): after the first Cell Count histogram every dot-plot redraw raised,
the plot stayed empty and a moved gate line was never saved (Herb, 2026-10-02). Mechanical refactors that turn
closure locals into ``self.`` attributes can do it again anywhere, so the whole package is checked.
"""
import ast
import os

HERE = os.path.dirname(os.path.abspath(__file__))


def shadowing_assignments(root):
    """``[(relative_path, line, class, name)]`` for every ``self.<name> = ...`` inside a class whose own
    body defines a method ``<name>``."""
    hits = []
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            if not fn.endswith(".py"):
                continue
            path = os.path.join(dirpath, fn)
            try:
                tree = ast.parse(open(path, encoding="utf-8").read())
            except SyntaxError:
                continue
            for cls in (n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)):
                methods = {n.name for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
                for node in ast.walk(cls):
                    targets = []
                    if isinstance(node, ast.Assign):
                        targets = node.targets
                    elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
                        targets = [node.target]
                    for t in targets:
                        if (isinstance(t, ast.Attribute) and isinstance(t.value, ast.Name)
                                and t.value.id == "self" and t.attr in methods):
                            hits.append((os.path.relpath(path, root), node.lineno, cls.name, t.attr))
    return hits


def test_no_instance_attribute_shadows_its_own_method():
    hits = shadowing_assignments(os.path.join(HERE, "raman"))
    assert hits == [], f"self.<method> = ... hides the method for the object's lifetime: {hits}"


def test_the_guard_finds_a_shadowing_assignment(tmp_path):
    """Control: the scan does see the pattern it guards against."""
    pkg = tmp_path / "pkg"
    pkg.mkdir()
    (pkg / "m.py").write_text("class W:\n    def _brush(self, c):\n        return c\n"
                              "    def draw(self):\n        self._brush = 1\n", encoding="utf-8")
    assert shadowing_assignments(str(pkg)) == [(os.path.join("m.py"), 5, "W", "_brush")]
