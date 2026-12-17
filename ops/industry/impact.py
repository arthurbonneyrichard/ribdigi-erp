"""Which industries does a change touch?

    python ops/industry/impact.py origin/production HEAD     # changed files between two refs
    python ops/industry/impact.py --files a.py b.tsx          # an explicit list
    python ops/industry/impact.py --tests restaurant          # test files of one industry's suite

Fail-safe rules:
  * a file not listed in industries.json is shared and affects every industry;
  * a desk module imported by shared code is a "bridge" and also affects every industry;
  * a desk module imported by another desk affects that desk too.
This report supports release review. It never replaces the full test suite.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import json
import subprocess
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = json.loads((Path(__file__).with_name("industries.json")).read_text(encoding="utf-8"))
INDUSTRIES: dict[str, dict] = CONFIG["industries"]
# Registering a router in these files is wiring, not use of the desk's behaviour.
ROUTER_REGISTRY = {"api", "main"}


def _match(path: str, pattern: str) -> bool:
    if pattern.endswith("/**"):
        return path.startswith(pattern[:-2])
    # "*" must not cross a folder, so backend/app/restaurant*.py cannot match a file in a subfolder.
    p_parts, q_parts = path.split("/"), pattern.split("/")
    return len(p_parts) == len(q_parts) and all(fnmatch.fnmatchcase(a, b) for a, b in zip(p_parts, q_parts))


def owners(path: str) -> set[str]:
    path = path.replace("\\", "/")
    return {name for name, spec in INDUSTRIES.items() if any(_match(path, pat) for pat in spec["paths"])}


def import_graph(root: Path = ROOT) -> dict[str, set[str]]:
    """backend/app module name -> app modules it imports."""
    app = root / "backend" / "app"
    modules = {".".join(f.relative_to(app).with_suffix("").parts): f for f in app.rglob("*.py")}
    graph: dict[str, set[str]] = {}
    for name, file in modules.items():
        found: set[str] = set()
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)  # parsing for imports only
            tree = ast.parse(file.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                if node.level:
                    base = mod
                elif mod == "app" or mod.startswith("app."):
                    base = mod[4:]
                else:
                    continue
                for alias in node.names:
                    full = f"{base}.{alias.name}" if base else alias.name
                    target = full if full in modules else base
                    if target in modules:
                        found.add(target)
            elif isinstance(node, ast.Import):
                found.update(a.name[4:] for a in node.names if a.name.startswith("app.") and a.name[4:] in modules)
        found.discard(name)
        graph[name] = found
    return graph


def module_owners(module: str) -> set[str]:
    return owners(f"backend/app/{module.replace('.', '/')}.py")


def dependents(module: str, graph: dict[str, set[str]]) -> tuple[set[str], set[str]]:
    """(other desks, shared modules) that import this desk module, followed through other desk modules."""
    desks: set[str] = set()
    shared: set[str] = set()
    seen, todo = {module}, [module]
    while todo:
        target = todo.pop()
        for importer, imports in graph.items():
            if target not in imports or importer in seen:
                continue
            seen.add(importer)
            own = module_owners(importer)
            if own:
                desks |= own
                todo.append(importer)
            elif not (importer in ROUTER_REGISTRY and target.endswith("_api")):
                shared.add(importer)
    return desks, shared


def impact(files: list[str], graph: dict[str, set[str]] | None = None) -> dict:
    graph = import_graph() if graph is None else graph
    affected: set[str] = set()
    reasons: list[str] = []
    everything = False
    for raw in files:
        path = raw.replace("\\", "/")
        if path.startswith("docs/") or path.endswith(".md"):
            continue
        own = owners(path)
        if not own:
            everything = True
            reasons.append(f"{path}: shared file")
            continue
        affected |= own
        if path.startswith("backend/app/") and path.endswith(".py"):
            module = path[len("backend/app/") : -3].replace("/", ".")
            desks, shared = dependents(module, graph)
            affected |= desks
            if shared:
                everything = True
                reasons.append(f"{path}: used by shared code ({', '.join(sorted(shared))})")
    if everything:
        affected = set(INDUSTRIES)
    return {"industries": sorted(affected), "shared_change": everything, "reasons": reasons}


def test_files(industry: str, root: Path = ROOT) -> list[str]:
    tests = root / "backend" / "tests"
    patterns = INDUSTRIES[industry]["tests"] + CONFIG["shared_tests"]
    return sorted({f"tests/{f.name}" for f in tests.glob("test_*.py") if any(fnmatch.fnmatchcase(f.name, p) for p in patterns)})


def changed_files(base: str, head: str) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--name-only", "--no-renames", f"{base}...{head}"],
        check=True, capture_output=True, text=True, encoding="utf-8",
    ).stdout
    return [line for line in out.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("base", nargs="?")
    parser.add_argument("head", nargs="?", default="HEAD")
    parser.add_argument("--files", nargs="*")
    parser.add_argument("--tests", choices=sorted(INDUSTRIES))
    args = parser.parse_args(argv)
    if args.tests:
        print(" ".join(test_files(args.tests)))
        return 0
    if args.files is None and not args.base:
        parser.error("give a base ref, --files or --tests")
    report = impact(args.files if args.files is not None else changed_files(args.base, args.head))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
