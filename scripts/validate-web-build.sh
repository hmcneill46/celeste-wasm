#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=web-env.sh
source "$SCRIPT_DIR/web-env.sh"

if [[ $# -ne 1 ]]; then
	printf 'Usage: %s RELEASE_DIRECTORY\n' "$0" >&2
	exit 2
fi

exec python3 "$SCRIPT_DIR/validate-web-build.py" "$1"
