#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=web-env.sh
source "$SCRIPT_DIR/web-env.sh"

verify=0
if [[ "${1:-}" == "--verify" ]]; then
	verify=1
	shift
fi
if [[ $# -ne 1 ]]; then
	printf 'Usage: %s [--verify] RELEASE_DIRECTORY\n' "$0" >&2
	exit 2
fi

args=("$SCRIPT_DIR/web_server.py" "$1" --host 127.0.0.1 --port 38657)
if (( verify )); then
	args+=(--verify)
fi
exec python3 "${args[@]}"
