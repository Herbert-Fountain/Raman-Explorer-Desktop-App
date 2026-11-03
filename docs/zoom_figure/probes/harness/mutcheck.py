"""Mutation-check shape. Two ways in, both leave the source alone:
  A. Named one-line mutants, written by hand for a guard you care about. Each says which test should catch it.
  B. Automatic small mutants from the module's own AST (a comparison flipped, a constant nudged, + swapped with -).
A mutant runs against a temp copy. "overlay" mode mutates one module and leaves the rest of the tree where it is, so a 532-file tree need not be copied.
Exit code is non-zero when a named mutant survives or the unmutated baseline fails."""
import ast, copy, os, shutil, subprocess, sys, tempfile, time, json
HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = os.path.join(HERE, "mutation_demo")
MODULE_REL = os.path.join("demo_pkg", "core.py")
TESTS = "test_core.py"
NAMED = [
    ("js_round becomes built-in round", "return math.floor(x + 0.5)", "return round(x)", "test_js_round_half_up"),
    ("own clamp becomes min-max order swap", "return max(a, min(v, b))", "return min(b, max(v, a))", "test_clamp_when_a_above_b"),
    ("inverse table: rot 90 loses -w", "rx, ry, rw, rh = y, H - x - w, h, w", "rx, ry, rw, rh = y, H - x, h, w", "test_inverse_rect_against_forward_transform"),
    ("flip_h dropped", "rx = W - rx - rw", "rx = rx", "test_inverse_rect_against_forward_transform"),
    ("Screen becomes additive", "return 1 - (1 - a) * (1 - b)", "return a + b", "test_screen_formula"),
    ("Aligning no longer refuses export", 's in ("Aligning", "Could Not Align", "Not Checked")', 's in ("Could Not Align", "Not Checked")', "test_export_refused_during_aligning"),
    ("objective allowed as a scale source", '"well_geometry")', '"well_geometry", "objective")', "test_objective_is_not_a_scale_source"),
    ("label size unprotected: 7 becomes 8", "H * 7 / 100", "H * 8 / 100", None),
]
ENV = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")


def run_tests(cwd, extra_env=None):
    env = dict(ENV, **(extra_env or {}))
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-B", "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "--no-header", TESTS], cwd=cwd, capture_output=True, text=True, env=env, timeout=120)
    dt = time.perf_counter() - t0
    failed = [ln.split(" ")[1].split("::")[-1] for ln in r.stdout.splitlines() if ln.startswith("FAILED")]
    return r.returncode, failed, dt, r.stdout[-300:]


def temp_copy():
    d = tempfile.mkdtemp(prefix="mut_", dir=HERE)
    shutil.copytree(DEMO, d, dirs_exist_ok=True)
    return d


def apply_line(path, old, new):
    src = open(path, encoding="utf-8").read()
    if src.count(old) != 1:
        raise SystemExit(f"mutant target must occur exactly once, found {src.count(old)}: {old!r}")
    open(path, "w", encoding="utf-8").write(src.replace(old, new))


def named():
    d = temp_copy()
    rc, failed, dt, _ = run_tests(d)
    shutil.rmtree(d)
    print(f"baseline: exit {rc} in {dt:.2f} s")
    if rc != 0:
        raise SystemExit("baseline must pass before any mutant means anything")
    bad = 0
    tot = 0.0
    for name, old, new, want in NAMED:
        d = temp_copy()
        apply_line(os.path.join(d, MODULE_REL), old, new)
        rc, failed, dt, tail = run_tests(d)
        tot += dt
        shutil.rmtree(d)
        killed = rc != 0
        right = killed and (want is None or want in failed)
        verdict = "KILLED" if killed else "SURVIVED"
        note = ""
        if want and not killed:
            note = f"  <-- guard {want} did not catch it"
            bad += 1
        elif want and killed and not right:
            note = f"  (caught by {failed}, expected {want})"
        elif want is None and not killed:
            note = "  (expected: this code has no test, which is the point)"
        print(f"  {verdict:8s} {name:42s} by {failed} {dt:.2f} s{note}")
    print(f"named mutants: {len(NAMED)}, {tot:.1f} s total, unexpected survivors {bad}")
    return bad


# ---- automatic mutants, from the AST
class Flip(ast.NodeTransformer):
    SWAPS = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Div, ast.Div: ast.Mult}

    def __init__(s, target):
        s.i = -1
        s.target = target
        s.desc = None

    def _hit(s, node):
        s.i += 1
        return s.i == s.target

    def visit_BinOp(s, n):
        s.generic_visit(n)
        if type(n.op) in s.SWAPS and s._hit(n):
            s.desc = f"line {n.lineno}: {type(n.op).__name__} swapped"
            n.op = s.SWAPS[type(n.op)]()
        return n

    def visit_Compare(s, n):
        s.generic_visit(n)
        if isinstance(n.ops[0], ast.Eq) and s._hit(n):
            s.desc = f"line {n.lineno}: == became !="
            n.ops[0] = ast.NotEq()
        elif isinstance(n.ops[0], ast.In) and s._hit(n):
            s.desc = f"line {n.lineno}: in became not in"
            n.ops[0] = ast.NotIn()
        return n

    def visit_Constant(s, n):
        if isinstance(n.value, (int, float)) and not isinstance(n.value, bool) and s._hit(n):
            s.desc = f"line {n.lineno}: constant {n.value} became {n.value + 1}"
            return ast.copy_location(ast.Constant(n.value + 1), n)
        return n


def auto():
    src_path = os.path.join(DEMO, MODULE_REL)
    tree = ast.parse(open(src_path, encoding="utf-8").read())
    k = 0
    killed = survived = 0
    surv = []
    t0 = time.perf_counter()
    while True:
        tr = Flip(k)
        new = tr.visit(copy.deepcopy(tree))
        if tr.desc is None:
            break
        d = temp_copy()
        open(os.path.join(d, MODULE_REL), "w", encoding="utf-8").write(ast.unparse(new))
        rc, failed, dt, _ = run_tests(d)
        shutil.rmtree(d)
        if rc != 0:
            killed += 1
        else:
            survived += 1
            surv.append(tr.desc)
        k += 1
    print(f"automatic mutants: {k}, killed {killed}, survived {survived}, {time.perf_counter() - t0:.1f} s")
    print("  survivors:", surv)


def overlay_shape():
    """The route for the real tree: load the mutated file under the real dotted name, then run the named tests in place. Nothing in the tree changes."""
    d = tempfile.mkdtemp(prefix="mut_ov_", dir=HERE)
    mutated = os.path.join(d, "core_mutant.py")
    shutil.copyfile(os.path.join(DEMO, MODULE_REL), mutated)
    apply_line(mutated, "return math.floor(x + 0.5)", "return round(x)")
    boot = os.path.join(d, "mutant_boot.py")
    open(boot, "w", encoding="utf-8").write(
        "import importlib.util, sys, importlib\n"
        "import demo_pkg\n"
        f"spec = importlib.util.spec_from_file_location('demo_pkg.core', r'{mutated}')\n"
        "m = importlib.util.module_from_spec(spec)\n"
        "sys.modules['demo_pkg.core'] = m\n"
        "spec.loader.exec_module(m)\n"
        "demo_pkg.core = m\n")
    env = dict(ENV, PYTHONPATH=d + os.pathsep + DEMO)
    t0 = time.perf_counter()
    r = subprocess.run([sys.executable, "-B", "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "-p", "mutant_boot", "--no-header", TESTS], cwd=DEMO, capture_output=True, text=True, env=env, timeout=120)
    print(f"overlay route: exit {r.returncode} in {time.perf_counter() - t0:.2f} s, tree untouched; failing:", [ln for ln in r.stdout.splitlines() if ln.startswith("FAILED")])
    shutil.rmtree(d)


if __name__ == "__main__":
    bad = named()
    overlay_shape()
    auto()
    left = [x for x in os.listdir(HERE) if x.startswith("mut_")]
    print("temp copies left behind:", left)
    sys.exit(1 if bad else 0)
