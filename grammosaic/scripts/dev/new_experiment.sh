#!/usr/bin/env bash
# Print a fresh private directory for one local experiment.
set -eu
if [[ $# != 1 || -z $1 || $1 == */* || $1 == .* ]]; then
  echo "Usage: bash scripts/dev/new_experiment.sh NAME" >&2
  exit 2
fi
app=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
mkdir -p -- "$app/runtime/development"
mktemp -d -- "$app/runtime/development/$1-XXXXXXXX"
