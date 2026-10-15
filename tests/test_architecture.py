"""Guards the loose coupling: the EBI Search side never depends on MCP."""

import ast
from pathlib import Path

import pytest

PACKAGE = Path(__file__).parent.parent / "src" / "ebisearch_mcp"
EBI_SIDE = [
    PACKAGE / "client.py",
    PACKAGE / "exceptions.py",
    *sorted((PACKAGE / "models").glob("*.py")),
    *sorted((PACKAGE / "helpers").glob("*.py")),
]


def imported_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text())
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            modules.add(node.module)
    return modules


@pytest.mark.parametrize("path", EBI_SIDE, ids=lambda path: path.name)
def test_ebi_search_side_does_not_import_mcp(path: Path) -> None:
    forbidden = {
        module
        for module in imported_modules(path)
        if module.split(".")[0] in {"mcp", "mcp_types"}
        or module.startswith(("ebisearch_mcp.server", "ebisearch_mcp.tools"))
    }
    assert not forbidden, f"{path.name} imports {forbidden}"
