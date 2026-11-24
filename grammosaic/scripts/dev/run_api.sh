#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$script_dir/env.sh"
cd "$script_dir/../.."
# A development server must never open the ordinary account/research store.
python - <<'PY'
import os
from pathlib import Path
from grammosaic.config import PROJECT_ROOT, ResourceConfig

if not os.environ.get("GRAMMOSAIC_RUNTIME_ROOT"):
    raise SystemExit("Development API requires explicit GRAMMOSAIC_RUNTIME_ROOT under runtime/development/.")
config = ResourceConfig()
root = config.runtime_root.resolve()
development = (PROJECT_ROOT / "runtime/development").resolve()
if not root.is_relative_to(development) or root == development:
    raise SystemExit("Development API runtime must be a task directory under runtime/development/.")
prefix = "sqlite+pysqlite:///"
if not config.database_url.startswith(prefix):
    raise SystemExit("Development API requires a file-backed SQLite database in its isolated runtime.")
database = Path(config.database_url.removeprefix(prefix)).resolve()
if not database.is_relative_to(root):
    raise SystemExit("Development API database must be inside its isolated runtime.")
PY
exec python -m uvicorn scripts.ops.serve_workspace:create_development_app --factory --host 127.0.0.1 --port "${GRAMMOSAIC_API_PORT:-9019}"
