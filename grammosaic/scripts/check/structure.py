"""Check domain dependencies and current documentation without opening installed resources."""

import ast
from pathlib import Path

from grammosaic.config import PROJECT_ROOT
from scripts.check.docs import check as check_docs

RETIRED_PACKAGES = (
    "grammosaic.application",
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


def check(root: Path = PROJECT_ROOT):
    errors = []
    for name in ("application", "capabilities", "auth", "infrastructure"):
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
            imports = []
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Import):
                    imports.extend(item.name for item in node.names)
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        from importlib.util import resolve_name

                        imports.append(
                            resolve_name("." * node.level + (node.module or ""), package)
                        )
                    else:
                        imports.append(node.module or "")
            for name in imports:
                if (
                    name.startswith("test_")
                    or (name.startswith("tests.") and ".test_" in name)
                    or any(name == old or name.startswith(old + ".") for old in RETIRED_PACKAGES)
                ):
                    errors.append(f"{relative}: obsolete import {name}")
                if "archive" in name.split("."):
                    errors.append(f"{relative}: archive runtime dependency {name}")
                if module.startswith("grammosaic.platform.") and name.startswith(
                    (
                        "grammosaic.app",
                        "grammosaic.data",
                        "grammosaic.modeling",
                        "grammosaic.assistant",
                    )
                ):
                    errors.append(f"{relative}: platform depends on a domain: {name}")
                if (
                    module.startswith("grammosaic.data.")
                    and path.name != "http.py"
                    and name.startswith(
                        (
                            "grammosaic.app",
                            "grammosaic.assistant",
                            "grammosaic.modeling",
                        )
                    )
                ):
                    errors.append(f"{relative}: sample/source facts depend on a workflow: {name}")
                if module.startswith("grammosaic.modeling.methods.") and name.startswith(
                    (
                        "grammosaic.app",
                        "grammosaic.assistant",
                        "grammosaic.modeling.plans",
                        "grammosaic.modeling.runs",
                    )
                ):
                    errors.append(
                        f"{relative}: scientific calculation depends on an application service: "
                        f"{name}"
                    )
    errors.extend(check_docs(root))
    if errors:
        raise SystemExit("\n".join(errors))
    print("Domain boundaries and current documentation links passed")


if __name__ == "__main__":
    check()
