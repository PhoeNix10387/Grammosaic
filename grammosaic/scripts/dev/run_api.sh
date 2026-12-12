#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
source "$script_dir/env.sh"
cd "$script_dir/../.."
# The application factory checks the actual runtime and database before opening either.
exec python -m uvicorn scripts.ops.serve_workspace:create_development_app --factory --host 127.0.0.1 --port "${GRAMMOSAIC_API_PORT:-9022}"
