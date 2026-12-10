"""Reject accidental duplicate module/class methods such as a shadowed handler."""
import ast
from pathlib import Path
import sys


def findings(root):
    errors = []
    for path in sorted(Path(root).rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        for scope in ast.walk(tree):
            if not isinstance(scope, (ast.Module, ast.ClassDef)):
                continue
            seen = {}
            for node in scope.body:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    continue
                decorators = getattr(node, "decorator_list", [])
                property_update = any(isinstance(d, ast.Attribute) and d.attr in ("setter", "deleter") for d in decorators)
                if node.name in seen and not property_update:
                    errors.append(f"{path}:{node.lineno}: duplicate {node.name} (first at {seen[node.name]})")
                seen[node.name] = node.lineno
    return errors


if __name__ == "__main__":
    errors = findings(Path(__file__).resolve().parents[1] / "app")
    print("\n".join(errors) if errors else "No duplicate module or class definitions.")
    sys.exit(bool(errors))
