#!/usr/bin/env bash

# A relocated installation can select its own tools and asset directories.
# A caller-supplied secrets file selects an isolated runtime even if the
# installation exports a different default. Honor it before sourcing credentials.
grammosaic_caller_secrets="${GRAMMOSAIC_SECRETS_FILE:-}"
grammosaic_install_env="$(dirname -- "${BASH_SOURCE[0]}")/env.local.sh"
if [[ -f "$grammosaic_install_env" ]]; then
  source "$grammosaic_install_env" || return 1
fi
if [[ -n "$grammosaic_caller_secrets" ]]; then
  export GRAMMOSAIC_SECRETS_FILE="$grammosaic_caller_secrets"
fi
unset grammosaic_install_env grammosaic_caller_secrets

# Credentials are private, outside the repository, and need no interactive shell.
grammosaic_secrets_file="${GRAMMOSAIC_SECRETS_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/grammosaic/secrets.env}"
if [[ -f "$grammosaic_secrets_file" ]]; then
  grammosaic_allexport_was_set=false
  [[ $- == *a* ]] && grammosaic_allexport_was_set=true
  set -a
  source "$grammosaic_secrets_file"
  # A caller using "source env.sh || exit 1" cannot rely on errexit here.
  grammosaic_secrets_status=$?
  if [[ "$grammosaic_allexport_was_set" == false ]]; then set +a; fi
  unset grammosaic_allexport_was_set
  if [[ "$grammosaic_secrets_status" != 0 ]]; then
    unset grammosaic_secrets_status grammosaic_secrets_file
    return 1 2>/dev/null || exit 1
  fi
  unset grammosaic_secrets_status
fi

conda_root="${GRAMMOSAIC_CONDA_ROOT:-$HOME/.local/miniforge3}"
grammosaic_python_prefix="${conda_root}/envs/grammosaic"
active_python_prefix="$(python -c 'import os, sys; print(os.path.realpath(sys.prefix))' 2>/dev/null || true)"
if [[ "${active_python_prefix}" != "$(realpath -m "${grammosaic_python_prefix}")" ]]; then
  if [[ ! -f "${conda_root}/etc/profile.d/conda.sh" ]]; then
    printf '%s\n' "Grammosaic environment error: conda.sh was not found under ${conda_root}." >&2
    return 1 2>/dev/null || exit 1
  fi
  # shellcheck disable=SC1091
  if ! source "${conda_root}/etc/profile.d/conda.sh" || ! conda activate "${grammosaic_python_prefix}"; then
    printf '%s\n' "Grammosaic environment error: maintained Python environment activation failed." >&2
    return 1 2>/dev/null || exit 1
  fi
fi
if [[ "$(python -c 'import os, sys; print(os.path.realpath(sys.prefix))' 2>/dev/null)" != "$(realpath -m "${grammosaic_python_prefix}")" ]]; then
  printf '%s\n' "Grammosaic environment error: maintained Python environment is required." >&2
  return 1 2>/dev/null || exit 1
fi

node_major="$(node --version 2>/dev/null | sed -E 's/^v([0-9]+).*/\1/' || true)"
if [[ "${node_major}" != "24" ]]; then
  nvm_root="${NVM_DIR:-$HOME/.nvm}"
  if [[ ! -s "${nvm_root}/nvm.sh" ]]; then
    printf '%s\n' "Grammosaic environment error: Node 24 is unavailable and nvm.sh was not found." >&2
    return 1 2>/dev/null || exit 1
  fi
  # shellcheck disable=SC1090
  if ! source "${nvm_root}/nvm.sh" || ! nvm use 24 >/dev/null; then
    printf '%s\n' "Grammosaic environment error: Node 24 activation failed." >&2
    return 1 2>/dev/null || exit 1
  fi
fi

python_version="$(python -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
if [[ "${python_version}" != "3.12" ]]; then
  printf '%s\n' "Grammosaic environment error: Python 3.12 is required; found ${python_version}." >&2
  return 1 2>/dev/null || exit 1
fi

if [[ "$(node --version)" != v24.* ]]; then
  printf '%s\n' "Grammosaic environment error: Node 24 is required." >&2
  return 1 2>/dev/null || exit 1
fi

unset active_python_prefix grammosaic_python_prefix conda_root node_major nvm_root python_version grammosaic_secrets_file
