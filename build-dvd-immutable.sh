#!/usr/bin/env bash
set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export IMAGINEOS_IMMUTABLE=1
exec "${PROJECT_DIR}/build-dvd-remaster.sh" "$@"
