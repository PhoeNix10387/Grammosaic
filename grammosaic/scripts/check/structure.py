"""Check domain dependencies and current documentation without opening installed resources."""

import ast
from importlib.util import resolve_name
from pathlib import Path

from grammosaic.config import PROJECT_ROOT
from scripts.check.docs import check as check_docs

RETIRED_PACKAGES = (
    "grammosaic.application",
    "grammosaic.modeling",
    "grammosaic.app.preparations",
    "grammosaic.app.relationships",
    "scripts.modeling",
    "grammosaic.capabilities",
    "grammosaic.auth",
    "grammosaic.infrastructure",
    "scripts.evaluation",
    "scripts.frontend",
    "tests.unit",
    "grammosaic.literature",
    "scripts.literature",
    "grammosaic.platform.retrieval",
    "grammosaic.platform.qwen_retrieval",
)


def _imports(path, package):
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            yield from (item.name for item in node.names)
        elif isinstance(node, ast.ImportFrom):
            source = resolve_name("." * node.level + (node.module or ""), package)
            if source == "grammosaic":
                yield from (f"{source}.{item.name}" for item in node.names)
            else:
                yield source


def _boundary(module, name):
    if not module.startswith("grammosaic."):
        return None
    layer = module.split(".")[1]
    source = name.split(".")
    if source[0] in {"fastapi", "starlette"} and layer != "app":
        return "HTTP transport belongs in the app"
    if source[0] != "grammosaic" or len(source) < 2:
        return None
    dependency = source[1]
    if layer == "research":
        if dependency == "assistant":
            return "research records depend on assistant orchestration"
        if dependency == "app":
            return "research records depend on the app"
    if layer == "data" and dependency in {"app", "research", "assistant", "storage"}:
        return "sample/source facts depend on a workflow"
    if layer == "storage" and dependency in {"app", "research", "assistant", "data"}:
        return "SQL records depend on a domain"
    if layer == "platform" and dependency in {"app", "data", "research", "assistant", "storage"}:
        return "platform depends on a domain"
    return None


def check(root: Path = PROJECT_ROOT):
    errors = []
    for name in ("application", "capabilities", "auth", "infrastructure", "modeling"):
        if (root / "grammosaic" / name).exists():
            errors.append(f"Removed technical-layer package remains: grammosaic/{name}")
    for base in ("grammosaic", "tests", "scripts"):
        for path in (root / base).rglob("*.py"):
            relative = path.relative_to(root).as_posix()
            module = relative.removesuffix(".py").replace("/", ".")
            package = (
                module.removesuffix(".__init__")
                if path.name == "__init__.py"
                else module.rpartition(".")[0]
            )
            for name in _imports(path, package):
                if (
                    name.startswith("test_")
                    or (name.startswith("tests.") and ".test_" in name)
                    or any(name == old or name.startswith(old + ".") for old in RETIRED_PACKAGES)
                ):
                    errors.append(f"{relative}: obsolete import {name}")
                if "archive" in name.split("."):
                    errors.append(f"{relative}: archive runtime dependency {name}")
                if violation := _boundary(module, name):
                    errors.append(f"{relative}: {violation}: {name}")
    errors.extend(check_docs(root))
    if errors:
        raise SystemExit("\n".join(errors))
    print("Domain boundaries and current documentation links passed")


if __name__ == "__main__":
    check()
