#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=web-env.sh
source "$SCRIPT_DIR/web-env.sh"

LOCK_FILE="$WEBLESTE_ROOT/build/dependencies.lock"
STATICS_DIR="$WEBLESTE_ROOT/statics"
STATICS_RELEASE="$(webleste_lock_value statics.release)"
STATICS_BASE_URL="https://github.com/r58Playz/FNA-WASM-Build/releases/download/$STATICS_RELEASE"

fail() {
	printf 'fetch-web-dependencies: %s\n' "$*" >&2
	exit 1
}

for command_name in cmp curl git python3 shasum unzip; do
	command -v "$command_name" >/dev/null 2>&1 ||
		fail "required command is missing: $command_name"
done

mkdir -p "$STATICS_DIR"

download_asset() {
	local name="$1"
	local expected_hash="$2"
	local expected_size="$3"
	local destination="$STATICS_DIR/$name"
	local partial="${destination}.part"
	local actual_hash actual_size

	if [[ -f "$destination" ]]; then
		actual_hash="$(shasum -a 256 "$destination" | awk '{print $1}')"
		actual_size="$(wc -c <"$destination" | tr -d '[:space:]')"
		if [[ "$actual_hash" == "$expected_hash" && "$actual_size" == "$expected_size" ]]; then
			printf 'Verified cached statics asset: %s\n' "$name"
			return
		fi
		fail "existing statics/$name does not match the dependency lock"
	fi

	printf 'Downloading statics asset: %s\n' "$name"
	if ! curl -fL --retry 4 --retry-delay 2 -C - \
		-o "$partial" "$STATICS_BASE_URL/$name"; then
		printf 'Resume failed for %s; retrying from the beginning.\n' "$name"
		rm -f -- "$partial"
		curl -fL --retry 4 --retry-delay 2 \
			-o "$partial" "$STATICS_BASE_URL/$name"
	fi
	actual_hash="$(shasum -a 256 "$partial" | awk '{print $1}')"
	actual_size="$(wc -c <"$partial" | tr -d '[:space:]')"
	[[ "$actual_hash" == "$expected_hash" ]] ||
		fail "$name checksum mismatch (expected $expected_hash, got $actual_hash)"
	[[ "$actual_size" == "$expected_size" ]] ||
		fail "$name size mismatch (expected $expected_size, got $actual_size)"
	mv -f -- "$partial" "$destination"
}

while IFS=$'\t' read -r asset_name asset_hash asset_size; do
	download_asset "$asset_name" "$asset_hash" "$asset_size"
done < <(
	python3 - "$LOCK_FILE" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    assets = json.load(handle)["statics"]["assets"]
for name in sorted(assets):
    item = assets[name]
    print(f"{name}\t{item['sha256']}\t{item['size']}")
PY
)

extract_emsdk() {
	local archive="$STATICS_DIR/emsdk.zip"
	local destination="$STATICS_DIR/emsdk"
	local marker="$destination/.webleste-archive-sha256"
	local expected_hash
	expected_hash="$(
		python3 - "$LOCK_FILE" <<'PY'
import json
import sys
with open(sys.argv[1], encoding="utf-8") as handle:
    print(json.load(handle)["statics"]["assets"]["emsdk.zip"]["sha256"])
PY
	)"

	if [[ -f "$marker" ]] && [[ "$(<"$marker")" == "$expected_hash" ]]; then
		printf 'Verified extracted statics/emsdk marker.\n'
		return
	fi
	[[ ! -e "$destination" ]] ||
		fail "statics/emsdk exists without the expected archive marker"

	local stage="$STATICS_DIR/.emsdk.stage.$$"
	rm -rf -- "$stage"
	mkdir -p "$stage"
	python3 - "$archive" <<'PY'
from pathlib import PurePosixPath
import sys
import zipfile

archive = sys.argv[1]
with zipfile.ZipFile(archive) as bundle:
    names = [PurePosixPath(info.filename) for info in bundle.infolist()]
    if not names or any(path.is_absolute() or ".." in path.parts for path in names):
        raise SystemExit("emsdk.zip contains an unsafe path")
    if any(not path.parts or path.parts[0] != "emsdk" for path in names):
        raise SystemExit("emsdk.zip must contain exactly one top-level emsdk directory")
PY
	unzip -q "$archive" -d "$stage"
	printf '%s\n' "$expected_hash" >"$stage/emsdk/.webleste-archive-sha256"
	mv -- "$stage/emsdk" "$destination"
	rmdir "$stage"
	printf 'Extracted and verified statics/emsdk.\n'
}

ensure_clone() {
	local name="$1"
	local url="$2"
	local commit="$3"
	local patch="${4:-}"
	local destination="$WEBLESTE_ROOT/$name"
	local new_clone=0
	local status diff_file

	if [[ -e "$destination" && ! -d "$destination/.git" ]]; then
		fail "$name exists but is not the expected Git checkout"
	fi
	if [[ ! -d "$destination/.git" ]]; then
		printf 'Cloning %s at %s\n' "$name" "$commit"
		# Do not use partial-clone filters here. NLua references an older
		# Microsoft.Build.Tasks.Git whose repository reader supports Git format
		# 0 only; partial clones use format 1 even when all build files exist.
		git clone --no-checkout "$url" "$destination"
		new_clone=1
	fi
	[[ "$(git -C "$destination" remote get-url origin)" == "$url" ]] ||
		fail "$name has an unexpected origin URL"

	if ! git -C "$destination" cat-file -e "${commit}^{commit}" 2>/dev/null; then
		git -C "$destination" fetch --no-tags origin "$commit"
	fi
	if (( new_clone )); then
		git -C "$destination" checkout --detach "$commit"
	fi
	if [[ "$(git -C "$destination" rev-parse HEAD 2>/dev/null || true)" != "$commit" ]]; then
		[[ -z "$(git -C "$destination" status --porcelain --untracked-files=normal)" ]] ||
			fail "$name must be clean before changing its pinned commit"
		git -C "$destination" checkout --detach "$commit"
	fi
	git -C "$destination" submodule sync --recursive
	git -C "$destination" submodule update --init --recursive
	[[ "$(git -C "$destination" rev-parse HEAD)" == "$commit" ]] ||
		fail "$name did not resolve to $commit"

	if [[ -n "$patch" ]]; then
		status="$(git -C "$destination" status --porcelain --untracked-files=normal)"
		if [[ -z "$status" ]]; then
			git -C "$destination" apply --check "$WEBLESTE_ROOT/$patch"
			git -C "$destination" apply "$WEBLESTE_ROOT/$patch"
			printf 'Applied %s to %s.\n' "$patch" "$name"
		else
			[[ "$status" != *"?? "* ]] ||
				fail "$name contains unexpected untracked files"
			git -C "$destination" diff --cached --quiet ||
				fail "$name contains unexpected staged changes"
			diff_file="$(mktemp "$WEBLESTE_TOOLS_DIR/${name}.patch.XXXXXX")"
			git -C "$destination" diff --no-ext-diff --binary >"$diff_file"
			if ! cmp -s "$diff_file" "$WEBLESTE_ROOT/$patch"; then
				rm -f -- "$diff_file"
				fail "$name changes do not exactly match $patch"
			fi
			rm -f -- "$diff_file"
			git -C "$destination" apply --reverse --check "$WEBLESTE_ROOT/$patch"
			printf 'Verified existing %s application in %s.\n' "$patch" "$name"
		fi
	elif [[ -n "$(git -C "$destination" status --porcelain --untracked-files=normal)" ]]; then
		fail "$name contains unexpected tracked or untracked changes"
	fi

	submodule_status="$(git -C "$destination" submodule status --recursive)"
	if printf '%s\n' "$submodule_status" | grep -Eq '^[+-U]'; then
		fail "$name has an uninitialised or mismatched recursive submodule"
	fi
	submodule_changes="$(
		git -C "$destination" submodule foreach --quiet --recursive \
			'git status --porcelain --untracked-files=normal' 2>/dev/null
	)"
	[[ -z "$submodule_changes" ]] ||
		fail "$name has modified or untracked content in a recursive submodule"
}

while IFS=$'\t' read -r dep_name dep_url dep_commit dep_patch; do
	ensure_clone "$dep_name" "$dep_url" "$dep_commit" "$dep_patch"
done < <(
	python3 - "$LOCK_FILE" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    dependencies = json.load(handle)["git"]
for name, item in dependencies.items():
    print("\t".join((name, item["url"], item["commit"], item.get("patch", ""))))
PY
)

extract_emsdk

printf '\nPinned web dependencies are ready.\n'
printf '  Statics release: %s\n' "$STATICS_RELEASE"
python3 - "$LOCK_FILE" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    dependencies = json.load(handle)["git"]
for name, item in dependencies.items():
    print(f"  {name}: {item['commit']}")
PY
