#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=web-env.sh
source "$SCRIPT_DIR/web-env.sh"

DOWNLOAD_DIR="$WEBLESTE_TOOLS_DIR/downloads"
NODE_DIR="$WEBLESTE_TOOLS_DIR/node"
DOTNET_DIR="$DOTNET_ROOT"

fail() {
	printf 'bootstrap-web-toolchain: %s\n' "$*" >&2
	exit 1
}

require_command() {
	command -v "$1" >/dev/null 2>&1 || fail "required host command is missing: $1"
}

download_verified() {
	local url="$1"
	local destination="$2"
	local algorithm="$3"
	local expected="$4"
	local partial="${destination}.part"
	local actual

	if [[ -f "$destination" ]]; then
		actual="$(shasum -a "$algorithm" "$destination" | awk '{print $1}')"
		if [[ "$actual" == "$expected" ]]; then
			return
		fi
		printf 'Removing cached file with incorrect checksum: %s\n' "$destination"
		rm -f -- "$destination"
	fi

	printf 'Downloading %s\n' "$url"
	if ! curl -fL --retry 4 --retry-delay 2 -C - -o "$partial" "$url"; then
		printf 'Resume failed; retrying from the beginning.\n'
		rm -f -- "$partial"
		curl -fL --retry 4 --retry-delay 2 -o "$partial" "$url"
	fi
	actual="$(shasum -a "$algorithm" "$partial" | awk '{print $1}')"
	[[ "$actual" == "$expected" ]] ||
		fail "checksum mismatch for $url (expected $expected, got $actual)"
	mv -f -- "$partial" "$destination"
}

host_system="$(uname -s)"
host_arch="$(uname -m)"
case "$host_system:$host_arch" in
	Darwin:arm64)
		node_url_key="toolchain.node.darwinArm64Url"
		node_hash_key="toolchain.node.darwinArm64Sha256"
		node_platform="darwin-arm64"
		dotnet_hash_key="toolchain.dotnet.darwinArm64Sha512"
		dotnet_os="osx"
		dotnet_arch="arm64"
		;;
	Linux:x86_64)
		node_url_key="toolchain.node.linuxX64Url"
		node_hash_key="toolchain.node.linuxX64Sha256"
		node_platform="linux-x64"
		dotnet_hash_key="toolchain.dotnet.linuxX64Sha512"
		dotnet_os="linux"
		dotnet_arch="x64"
		;;
	*)
		fail "unsupported host: $host_system $host_arch (supported: Darwin arm64, Linux x86_64)"
		;;
esac

for command_name in curl git python3 shasum tar unzip; do
	require_command "$command_name"
done

mkdir -p \
	"$DOWNLOAD_DIR" \
	"$DOTNET_CLI_HOME" \
	"$NUGET_PACKAGES" \
	"$NUGET_HTTP_CACHE_PATH" \
	"$COREPACK_HOME" \
	"$PNPM_HOME" \
	"$PNPM_STORE_DIR"

NODE_VERSION="$(webleste_lock_value toolchain.node.version)"
NODE_URL="$(webleste_lock_value "$node_url_key")"
NODE_SHA256="$(webleste_lock_value "$node_hash_key")"
NODE_ARCHIVE="$DOWNLOAD_DIR/node-v${NODE_VERSION}-${node_platform}.tar.gz"

if [[ ! -x "$NODE_DIR/bin/node" ]] ||
	[[ "$("$NODE_DIR/bin/node" --version 2>/dev/null || true)" != "v$NODE_VERSION" ]]; then
	download_verified "$NODE_URL" "$NODE_ARCHIVE" 256 "$NODE_SHA256"
	node_stage="$WEBLESTE_TOOLS_DIR/node.stage.$$"
	rm -rf -- "$node_stage"
	mkdir -p "$node_stage"
	tar -xzf "$NODE_ARCHIVE" -C "$node_stage" --strip-components=1
	[[ "$("$node_stage/bin/node" --version)" == "v$NODE_VERSION" ]] ||
		fail "extracted Node version does not match v$NODE_VERSION"
	rm -rf -- "$NODE_DIR"
	mv -- "$node_stage" "$NODE_DIR"
fi

DOTNET_VERSION="$(webleste_lock_value toolchain.dotnet.sdkVersion)"
DOTNET_INSTALLER_URL="$(webleste_lock_value toolchain.dotnet.installerUrl)"
DOTNET_INSTALLER_SHA256="$(webleste_lock_value toolchain.dotnet.installerSha256)"
DOTNET_SDK_SHA512="$(webleste_lock_value "$dotnet_hash_key")"
DOTNET_INSTALLER="$DOWNLOAD_DIR/dotnet-install.sh"
DOTNET_ARCHIVE="$DOWNLOAD_DIR/dotnet-sdk-${DOTNET_VERSION}-${dotnet_os}-${dotnet_arch}.tar.gz"

if [[ ! -x "$DOTNET_DIR/dotnet" ]] ||
	! "$DOTNET_DIR/dotnet" --list-sdks 2>/dev/null |
		awk '{print $1}' | grep -Fxq "$DOTNET_VERSION"; then
	download_verified \
		"$DOTNET_INSTALLER_URL" \
		"$DOTNET_INSTALLER" \
		256 \
		"$DOTNET_INSTALLER_SHA256"
	dotnet_stage="$WEBLESTE_TOOLS_DIR/dotnet.stage.$$"
	rm -rf -- "$dotnet_stage" "$DOTNET_ARCHIVE"
	mkdir -p "$dotnet_stage"
	bash "$DOTNET_INSTALLER" \
		--version "$DOTNET_VERSION" \
		--install-dir "$dotnet_stage" \
		--architecture "$dotnet_arch" \
		--os "$dotnet_os" \
		--no-path \
		--keep-zip \
		--zip-path "$DOTNET_ARCHIVE"
	actual_sdk_sha="$(shasum -a 512 "$DOTNET_ARCHIVE" | awk '{print $1}')"
	if [[ "$actual_sdk_sha" != "$DOTNET_SDK_SHA512" ]]; then
		rm -rf -- "$dotnet_stage" "$DOTNET_ARCHIVE"
		fail "Microsoft SDK archive checksum mismatch"
	fi
	[[ "$("$dotnet_stage/dotnet" --version)" == "$DOTNET_VERSION" ]] ||
		fail "installed .NET SDK version does not match $DOTNET_VERSION"
	rm -rf -- "$DOTNET_DIR"
	mv -- "$dotnet_stage" "$DOTNET_DIR"
fi

PNPM_VERSION="$(webleste_lock_value toolchain.pnpm.version)"
export PATH="$NODE_DIR/bin:$PNPM_HOME:$DOTNET_DIR:$PATH"
command -v corepack >/dev/null 2>&1 ||
	fail "pinned Node distribution did not contain Corepack"
corepack enable pnpm
corepack prepare "pnpm@$PNPM_VERSION" --activate
[[ "$(pnpm --version)" == "$PNPM_VERSION" ]] ||
	fail "Corepack selected pnpm $(pnpm --version), expected $PNPM_VERSION"

command -v mono >/dev/null 2>&1 ||
	fail "Mono is required; install a current Mono distribution and rerun"
mono_version="$(mono --version | sed -n '1s/.*version \([0-9][0-9.]*\).*/\1/p')"
mono_major="${mono_version%%.*}"
mono_remainder="${mono_version#*.}"
mono_minor="${mono_remainder%%.*}"
if [[ ! "$mono_major" =~ ^[0-9]+$ ]] ||
	[[ ! "$mono_minor" =~ ^[0-9]+$ ]] ||
	(( mono_major < 6 || (mono_major == 6 && mono_minor < 12) )); then
	fail "Mono 6.12 or newer is required; found ${mono_version:-an unparseable version}"
fi

if webleste_web_workload_ready; then
	printf 'Verified pinned wasm-tools workload and host packs.\n'
else
	printf 'Installing the pinned wasm-tools workload into the repository-local SDK.\n'
	dotnet workload install wasm-tools \
		--skip-manifest-update
	webleste_web_workload_ready ||
		fail "wasm-tools restore completed without all pinned host packs"
fi

printf '\nRepository-local web toolchain ready:\n'
printf '  Node:   %s (%s)\n' "$(node --version)" "$(node -p 'process.arch')"
printf '  pnpm:   %s\n' "$(pnpm --version)"
printf '  .NET:   %s\n' "$(dotnet --version)"
printf '  Workload: wasm-tools %s\n' \
	"$(webleste_lock_value toolchain.dotnet.workloadVersion)"
printf '  Mono:   %s\n' "$(mono --version | sed -n '1p')"
printf '  Root:   %s\n' "$WEBLESTE_TOOLS_DIR"
printf '  NuGet:  %s\n' "$NUGET_PACKAGES"
