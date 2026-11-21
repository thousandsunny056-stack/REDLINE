"""P4 lints (T20): new modules read no buyer text or cost, import nothing forbidden or networked, keep Python 3.9 syntax
and the Z13 zero-value rule; decision code never references text artefacts."""
import ast
import unittest

from .test_lint import (FORBIDDEN_IMPORTS, PKG, SRC, imported_roots, numeric_or_defaults, optional_numeric_refs,
                        parse)

P4_MODULES = ("textfacts", "textgate", "composer")
DECISION_MODULES = ("strategy", "basket", "allocation", "numeric", "memory", "params")
TEXT_ARTEFACTS = {"composer", "_composer", "text_log", "_text_log", "text_faults", "_text_faults", "textfacts",
                  "textgate", "TextComposer", "Composition", "TextFacts", "TextRecord", "TextFault", "check"}
NETWORK = {"socket", "urllib", "http", "requests", "ssl", "ftplib", "smtplib", "asyncio", "subprocess"}
GATE_IMPORTS = {"__future__", "re", "dataclasses", "typing", "unicodedata", "textfacts"}


def identifiers(node):
    names = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name):
            names.add(sub.id)
        elif isinstance(sub, ast.Attribute):
            names.add(sub.attr)
        elif isinstance(sub, (ast.Import, ast.ImportFrom)):
            names |= {a.name.split(".")[0] for a in sub.names}
            if isinstance(sub, ast.ImportFrom) and sub.module:
                names.add(sub.module.split(".")[0])
    return names


class P4LintTests(unittest.TestCase):
    def test_new_modules_read_no_text_or_cost_and_import_nothing_forbidden(self):
        for name in P4_MODULES:
            tree = parse(PKG / f"{name}.py")
            self.assertFalse(imported_roots(tree) & (FORBIDDEN_IMPORTS | NETWORK), name)
            attrs = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
            self.assertFalse(attrs & {"text", "cost"}, f"{name}: reads buyer text or product cost")
            self.assertEqual(numeric_or_defaults(tree), [], name)
            self.assertEqual(optional_numeric_refs(tree), [], name)

    def test_the_gate_imports_only_re_typing_dataclasses_and_textfacts(self):
        tree = parse(PKG / "textgate.py")
        modules = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                modules |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                modules.add((node.module or "").split(".")[0])
        self.assertLessEqual(modules, GATE_IMPORTS)

    def test_python_39_syntax_and_future_annotations(self):
        for path in [PKG / f"{n}.py" for n in P4_MODULES + ("engine",)] + [SRC / "seller.py"]:
            tree = parse(path, feature_version=(3, 9))
            self.assertFalse([n for n in ast.walk(tree) if type(n).__name__ == "Match"], path.name)
            self.assertIn("from __future__ import annotations", path.read_text(encoding="utf-8"), path.name)

    def test_decision_code_never_references_text_artefacts(self):
        for name in DECISION_MODULES:
            self.assertFalse(identifiers(parse(PKG / f"{name}.py")) & TEXT_ARTEFACTS, name)
        tree = parse(PKG / "engine.py")
        engine = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CommercialEngine")
        for method in ("_choose", "_load", "decide"):
            body = next(n for n in engine.body if isinstance(n, ast.FunctionDef) and n.name == method)
            self.assertFalse(identifiers(body) & TEXT_ARTEFACTS, method)

    def test_no_network_import_anywhere_in_the_seller(self):
        for path in sorted(PKG.glob("*.py")) + [SRC / "seller.py"]:
            self.assertFalse(imported_roots(parse(path)) & NETWORK, path.name)

    def test_the_isolation_lint_detects_a_violation(self):
        bad = ast.parse("def _choose(self):\n    return self._composer.offer()\n")
        self.assertTrue(identifiers(bad) & TEXT_ARTEFACTS)


if __name__ == "__main__":
    unittest.main()
