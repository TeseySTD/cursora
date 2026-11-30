"""The Risk Engine's core stays pure: no I/O, clock, randomness or other API modules."""

import ast
from pathlib import Path

import pytest

import cursora_api.modules.risk as risk

RISK_DIR = Path(risk.__file__).parent
PURE_FILES = [
    RISK_DIR / "decision.py",
    RISK_DIR / "evaluator.py",
    RISK_DIR / "sensitivity.py",
    *sorted((RISK_DIR / "rules").glob("*.py")),
]
# Standard library modules without I/O, clock or randomness, the shared feature package, and
# the pure modules themselves.
ALLOWED = {"collections", "dataclasses", "enum", "re", "typing", "cursora_features"}
ALLOWED_RISK = {
    "cursora_api.modules.risk.decision",
    "cursora_api.modules.risk.evaluator",
    "cursora_api.modules.risk.sensitivity",
}


def _imports(path: Path) -> set[str]:
    modules: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


@pytest.mark.parametrize("path", PURE_FILES, ids=lambda path: path.name)
def test_pure_core_imports_nothing_impure(path: Path) -> None:
    for module in _imports(path):
        assert module.split(".")[0] in ALLOWED or module in ALLOWED_RISK, (
            f"{path.name} imports {module}"
        )
