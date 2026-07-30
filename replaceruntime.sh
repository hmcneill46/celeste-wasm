#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=scripts/web-env.sh
source "$ROOT/scripts/web-env.sh"

mode="prepare"
case "${1:-}" in
	"") ;;
	--prepare) mode="prepare" ;;
	--verify) mode="verify" ;;
	*)
		printf 'Usage: %s [--prepare|--verify]\n' "$0" >&2
		exit 2
		;;
esac

# FNA-WASM-Build carries runtime changes required by Webleste's dynamic
# MonoMod/Jiterpreter behavior. The official multithreaded browser-WASM NuGet
# pack is restored first, then this command replaces its data/lib/native
# payload transactionally. A stock runtime is never accepted silently.
exec python3 "$ROOT/scripts/runtime-pack.py" \
	"$mode" \
	--root "$ROOT" \
	--nuget-packages "$NUGET_PACKAGES"
