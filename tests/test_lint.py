"""AST guards: forbidden imports and attribute access (S2), Python 3.9 syntax (S6), zero-value lint (Z13)."""
import ast
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
PKG = SRC / "trustseller"
ENGINE_MODULES = ("engine", "basket", "strategy", "memory")                       # read buyer data and decide
ALL_P3_MODULES = ("params", "numeric", "allocation", "basket", "memory", "strategy", "engine")
FORBIDDEN_IMPORTS = {"validator", "random", "time", "datetime", "uuid", "socket", "urllib", "http", "os",
                     "subprocess", "requests", "ssl", "secrets"}
OPTIONAL_NUMERICS = {"last_offer_bp", "last_offer_total", "bid_bp", "bid_total", "ext", "rev", "paid", "listed",
                     "rem", "ask_bp", "ask_total", "target", "cap", "last_bp", "last_total"}


def source_files(names):
    return [(n, PKG / f"{n}.py") for n in names if (PKG / f"{n}.py").exists()]


def parse(path, feature_version=None):
    text = path.read_text(encoding="utf-8")
    return ast.parse(text, filename=str(path), feature_version=feature_version) if feature_version \
        else ast.parse(text, filename=str(path))


def imported_roots(tree):
    roots = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            roots |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            roots.add((node.module or "").split(".")[0])
            roots |= {a.name for a in node.names}
    return roots


def optional_numeric_refs(tree):
    """Bare names/attributes of optional numerics used where Python applies truthiness."""
    def flagged(node):
        return (isinstance(node, ast.Name) and node.id in OPTIONAL_NUMERICS) or \
               (isinstance(node, ast.Attribute) and node.attr in OPTIONAL_NUMERICS)

    hits = []
    for node in ast.walk(tree):
        tests = []
        if isinstance(node, (ast.If, ast.While, ast.IfExp, ast.Assert)):
            tests.append(node.test)
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            tests.append(node.operand)
        elif isinstance(node, ast.BoolOp):
            tests.extend(node.values)
        elif isinstance(node, ast.comprehension):
            tests.extend(node.ifs)
        hits += [(getattr(t, "lineno", 0), ast.dump(t)) for t in tests if flagged(t)]
    return hits


def numeric_or_defaults(tree):
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            for value in node.values:
                if isinstance(value, ast.Constant) and isinstance(value.value, (int, float)) \
                        and not isinstance(value.value, bool):
                    hits.append(node.lineno)
    return hits


class LintSelfTests(unittest.TestCase):
    """The lints must actually detect the defect class they guard against."""

    def test_detects_or_defaulting_and_bare_truth_tests(self):
        bad = ast.parse("x = last_offer_bp or 10000\nif bid_bp:\n    pass\ny = 1 if cap else 2\nz = not rem\n"
                        "w = a and ext\nq = [i for i in r if paid]\n")
        self.assertEqual(len(numeric_or_defaults(bad)), 1)
        self.assertEqual(len(optional_numeric_refs(bad)), 6)    # the `or` operand name counts too
        good = ast.parse("c = 10000 if last_offer_bp is None else last_offer_bp\nif bid_bp is not None and bid_bp >= 0:\n    pass\n")
        self.assertEqual((numeric_or_defaults(good), optional_numeric_refs(good)), ([], []))


class ModuleLintTests(unittest.TestCase):
    def test_z13_no_numeric_truthiness_fallbacks(self):
        for name, path in source_files(ALL_P3_MODULES):
            tree = parse(path)
            self.assertEqual(numeric_or_defaults(tree), [], f"{name}: `x or <number>`")
            self.assertEqual(optional_numeric_refs(tree), [], f"{name}: truth test on an optional numeric")

    def test_s2_no_forbidden_imports_text_cost_or_outcome_construction(self):
        for name, path in source_files(ALL_P3_MODULES):
            tree = parse(path)
            self.assertFalse(imported_roots(tree) & FORBIDDEN_IMPORTS, name)
        for name, path in source_files(ENGINE_MODULES):
            tree = parse(path)
            attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
            self.assertFalse(attrs & {"text", "cost"}, f"{name}: reads buyer text or product cost")
            calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
            self.assertNotIn("Outcome", calls, f"{name}: constructs an Outcome")

    def test_s6_python_39_syntax(self):
        for name, path in source_files(ALL_P3_MODULES + ("seller",)) + ([("seller", SRC / "seller.py")] if (SRC / "seller.py").exists() else []):
            tree = parse(path, feature_version=(3, 9))
            self.assertFalse([n for n in ast.walk(tree) if type(n).__name__ == "Match"], name)
            text = path.read_text(encoding="utf-8")
            self.assertIn("from __future__ import annotations", text, name)

    def test_all_p3_modules_exist_once_implemented(self):
        if (PKG / "engine.py").exists():                      # the full set is required once the engine lands
            missing = [n for n in ALL_P3_MODULES if not (PKG / f"{n}.py").exists()]
            self.assertEqual(missing, [])


if __name__ == "__main__":
    unittest.main()
