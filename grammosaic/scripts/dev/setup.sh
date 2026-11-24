#!/usr/bin/env bash
set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
project_root="$(cd -- "${script_dir}/../.." && pwd)"
# shellcheck disable=SC1091
source "${script_dir}/env.sh"

cd "${project_root}"
uv pip install --python "$(command -v python)" -e ../research-data -e ../research-literature -e ../research-methods -e '.[dev]'

printf '%s\n' "Dependencies are ready. Account initialization is explicit: python -m scripts.ops.initialize_workspace. No scientific resources or accounts are imported."
