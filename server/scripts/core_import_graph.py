"""
SCRIPT_CLASS: report
DESTRUCTIVE: no (read-only; prints a report, exits 0 regardless of findings)
DRY_RUN_DEFAULT: n/a
MANAGE_REGISTERED: no (run directly: python scripts/core_import_graph.py)

Report the internal import graph of core/*.py: circular imports and fan-in
(how many other core modules import each module).

Stdlib-only alternative to pydeps: pydeps needs the Graphviz `dot` binary to
render anything, which isn't installed here, and installing a system package
is a separate decision left to the user rather than a side effect of this
script. ast-based parsing gets the same signal without that dependency.
Only understands this repo's actual import style (`from core.x import y` /
`import core.x`) -- core/*.py doesn't use relative imports (see
devlogs/DEVLOG-2026-08.md, 2026-08-05 session, for how this was confirmed).
"""
from __future__ import annotations

import ast
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent.parent / "core"


class _ImportCollector(ast.NodeVisitor):
    """Collects internal core.* imports, split by whether they run at
    module-import time or only inside a function body. A module-level cycle
    would crash with ImportError; a function-level one is (often
    deliberately) a deferred import used to work around exactly that, so the
    two need reporting separately rather than lumped into one "cycle" list.
    """

    def __init__(self, modules: set[str]) -> None:
        self.modules = modules
        self.module_level: set[str] = set()
        self.any_level: set[str] = set()
        self._in_function = 0

    def _record(self, dotted: str | None) -> None:
        if not dotted:
            return
        parts = dotted.split(".")
        if parts[0] != "core" or len(parts) <= 1 or parts[1] not in self.modules:
            return
        self.any_level.add(parts[1])
        if not self._in_function:
            self.module_level.add(parts[1])

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self._record(alias.name)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self._record(node.module)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._in_function += 1
        self.generic_visit(node)
        self._in_function -= 1

    visit_AsyncFunctionDef = visit_FunctionDef


def internal_imports(path: Path, modules: set[str]) -> tuple[set[str], set[str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    collector = _ImportCollector(modules)
    collector.visit(tree)
    return collector.module_level - {path.stem}, collector.any_level - {path.stem}


def build_graphs() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    modules = {p.stem for p in CORE_DIR.glob("*.py")}
    module_level: dict[str, set[str]] = {}
    any_level: dict[str, set[str]] = {}
    for p in CORE_DIR.glob("*.py"):
        module_level[p.stem], any_level[p.stem] = internal_imports(p, modules)
    return module_level, any_level


def find_cycles(graph: dict[str, set[str]]) -> list[list[str]]:
    cycles: list[list[str]] = []
    seen_sets: set[frozenset[str]] = set()
    visited: set[str] = set()

    def dfs(node: str, path: list[str], on_path: set[str]) -> None:
        if node in on_path:
            cycle = path[path.index(node):] + [node]
            key = frozenset(cycle)
            if key not in seen_sets:
                seen_sets.add(key)
                cycles.append(cycle)
            return
        if node in visited:
            return
        visited.add(node)
        on_path.add(node)
        path.append(node)
        for dep in graph.get(node, ()):
            dfs(dep, path, on_path)
        path.pop()
        on_path.discard(node)

    for start in graph:
        dfs(start, [], set())
    return cycles


def _print_cycles(label: str, graph: dict[str, set[str]]) -> None:
    cycles = find_cycles(graph)
    if not cycles:
        print(f"OK: no {label} circular imports found among core/*.py.")
        return
    print(f"{label.capitalize()} circular imports found ({len(cycles)}):")
    for cycle in cycles:
        print("  " + " -> ".join(f"core/{n}.py" for n in cycle))


def main() -> int:
    module_level, any_level = build_graphs()

    fan_in: dict[str, int] = {name: 0 for name in any_level}
    for deps in any_level.values():
        for dep in deps:
            fan_in[dep] = fan_in.get(dep, 0) + 1

    print("Top 15 core/ modules by fan-in (most depended-on -- understand these first):")
    for name, count in sorted(fan_in.items(), key=lambda kv: -kv[1])[:15]:
        if count:
            print(f"  {count:>3}  core/{name}.py")

    print()
    print("-- module-level imports only (a cycle here means ImportError at import time) --")
    _print_cycles("module-level", module_level)

    print()
    print("-- including function-local/deferred imports (often a deliberate workaround")
    print("   for the module-level cycle above, but still signals tight coupling) --")
    _print_cycles("all-level", any_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
