#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=web-env.sh
source "$SCRIPT_DIR/web-env.sh"

mode="${1:---clean}"
case "$mode" in
	--clean | --incremental) ;;
	*)
		printf 'Usage: %s [--clean|--incremental]\n' "$0" >&2
		exit 2
		;;
esac

runtime=""
for candidate in docker podman nerdctl; do
	if command -v "$candidate" >/dev/null 2>&1; then
		runtime="$candidate"
		break
	fi
done
if [[ -z "$runtime" ]]; then
	printf '%s\n' \
		'No compatible headless container CLI was found.' \
		'Install/configure Docker Engine, Colima (Docker CLI), Podman, or nerdctl,' \
		'then rerun this script. Docker Desktop is not required.' >&2
	exit 1
fi

image_ref="webleste-build-linux-amd64:10.0.103"
platform="$(webleste_lock_value container.platform)"
printf 'Building pinned fallback image with %s (%s).\n' "$runtime" "$platform"
"$runtime" build \
	--platform "$platform" \
	-f "$WEBLESTE_ROOT/build/linux-amd64.Containerfile" \
	-t "$image_ref" \
	"$WEBLESTE_ROOT"

"$runtime" run --rm \
	--platform "$platform" \
	-v "$WEBLESTE_ROOT:/workspace" \
	-w /workspace \
	-e WEBLESTE_TOOLS_DIR=/workspace/.tools-linux-amd64 \
	"$image_ref" \
	bash -lc "./scripts/bootstrap-web-toolchain.sh && ./scripts/build-web.sh $mode"
