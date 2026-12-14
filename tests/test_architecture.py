"""Architecture rules enforced as tests.

Rule: ``the_turkish_commons.core`` must not depend on the pipeline framework. It may not
import ``datatrove`` or ``the_turkish_commons.dt`` (absolute or relative imports).

This is a static check over the source tree, so it works without
datatrove installed. Dynamic imports (``importlib.import_module``) are
not detected; code review covers those.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[1] / "src"
CORE_DIR = SRC_ROOT / "the_turkish_commons" / "core"
FORBIDDEN_IN_CORE = frozenset({"datatrove", "the_turkish_commons.dt"})


@dataclass(frozen=True)
class Violation:
    path: Path
    line: int
    module: str


def module_name(path: Path, src_root: Path) -> str:
    parts = list(path.relative_to(src_root).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def resolve_import_from(node: ast.ImportFrom, current: str, is_package: bool) -> str:
    if node.level == 0:
        return node.module or ""
    package = current if is_package else current.rpartition(".")[0]
    for _ in range(node.level - 1):
        package = package.rpartition(".")[0]
    return f"{package}.{node.module}" if node.module else package


def imported_modules(path: Path, src_root: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    current = module_name(path, src_root)
    is_package = path.name == "__init__.py"
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = resolve_import_from(node, current, is_package)
            found.append((node.lineno, base))
            # ``from the_turkish_commons import dt`` imports the subpackage too.
            found.extend((node.lineno, f"{base}.{alias.name}") for alias in node.names)
    return found


def is_forbidden(module: str, forbidden: frozenset[str]) -> bool:
    return any(module == f or module.startswith(f"{f}.") for f in forbidden)


def find_violations(
    package_dir: Path, src_root: Path, forbidden: frozenset[str]
) -> list[Violation]:
    violations: list[Violation] = []
    for path in sorted(package_dir.rglob("*.py")):
        for line, module in imported_modules(path, src_root):
            if is_forbidden(module, forbidden):
                violations.append(Violation(path, line, module))
    return violations


def test_core_does_not_import_framework() -> None:
    violations = find_violations(CORE_DIR, SRC_ROOT, FORBIDDEN_IN_CORE)
    assert violations == [], "\n".join(
        f"{v.path.relative_to(SRC_ROOT)}:{v.line} imports {v.module}" for v in violations
    )


def test_checker_detects_violations(tmp_path: Path) -> None:
    core = tmp_path / "the_turkish_commons" / "core"
    core.mkdir(parents=True)
    (tmp_path / "the_turkish_commons" / "__init__.py").write_text("", encoding="utf-8")
    (core / "__init__.py").write_text("", encoding="utf-8")
    (core / "ok.py").write_text("import unicodedata\nfrom . import sibling\n", encoding="utf-8")
    (core / "bad_abs.py").write_text("import datatrove.pipeline\n", encoding="utf-8")
    (core / "bad_from.py").write_text("from datatrove.data import Document\n", encoding="utf-8")
    (core / "bad_rel.py").write_text("from ..dt import adapters\n", encoding="utf-8")
    (core / "bad_pkg.py").write_text("from the_turkish_commons import dt\n", encoding="utf-8")

    violations = find_violations(core, tmp_path, FORBIDDEN_IN_CORE)

    flagged = {v.path.name for v in violations}
    assert flagged == {"bad_abs.py", "bad_from.py", "bad_rel.py", "bad_pkg.py"}
