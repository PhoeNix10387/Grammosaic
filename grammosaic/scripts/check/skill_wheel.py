"""Check packaged skills from a wheel, outside the checkout and without docs or models."""

import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

CODE = """
import sys
sys.path.insert(0, sys.argv[1])
import grammosaic.assistant.skills.registry as skill_module
assert skill_module.__file__.startswith(sys.argv[1] + "/"), "Imported an editable checkout"
from grammosaic.assistant.skills.registry import SkillRegistry
registry = SkillRegistry()
for skill in registry.catalogue():
    for part in registry.parts(skill["id"]):
        content = registry.load(skill["id"], part)["content"]
        assert content.strip()
assert "torch" not in sys.modules
assert "grammosaic.config" not in sys.modules
print("Packaged skill resources read without checkout/docs/model imports")
"""

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    args = parser.parse_args()
    if not args.wheel.is_file():
        parser.error("Supply an existing built wheel")
    with tempfile.TemporaryDirectory() as cwd:
        subprocess.run(
            [sys.executable, "-I", "-c", CODE, str(args.wheel.resolve())], cwd=cwd, check=True
        )
