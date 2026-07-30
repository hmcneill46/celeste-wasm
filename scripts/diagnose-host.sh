#!/usr/bin/env bash

# Read-only host diagnostics for the Webleste iOS project.
# This script reports state but does not install, update, or configure anything.

set -u

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd)"
REPO_ROOT="$(cd -- "${SCRIPT_DIR}/.." >/dev/null 2>&1 && pwd)"

missing=()
warnings=()

section() {
	printf '\n== %s ==\n' "$1"
}

has_command() {
	command -v "$1" >/dev/null 2>&1
}

add_missing() {
	missing+=("$1")
}

add_warning() {
	warnings+=("$1")
}

first_line() {
	sed -n '1p'
}

section "Host"
if has_command sw_vers; then
	printf 'macOS: %s (%s, build %s)\n' \
		"$(sw_vers -productVersion 2>/dev/null || printf 'unknown')" \
		"$(sw_vers -productName 2>/dev/null || printf 'unknown')" \
		"$(sw_vers -buildVersion 2>/dev/null || printf 'unknown')"
else
	printf 'macOS: unable to query (sw_vers missing)\n'
	add_missing "macOS host tools (sw_vers)"
fi

machine_arch="$(uname -m 2>/dev/null || printf 'unknown')"
printf 'Kernel architecture: %s\n' "$machine_arch"
if [[ "$machine_arch" != "arm64" ]]; then
	add_warning "Development host is expected to be Apple Silicon (arm64), but uname reports ${machine_arch}."
fi

section "Xcode and Apple SDKs"
developer_dir=""
if has_command xcode-select; then
	developer_dir="$(xcode-select -p 2>/dev/null || true)"
	printf 'Selected developer directory: %s\n' "${developer_dir:-unavailable}"
else
	printf 'Selected developer directory: unavailable (xcode-select missing)\n'
	add_missing "Xcode command-line selection tools"
fi

if has_command xcodebuild; then
	xcodebuild -version 2>&1
	if xcodebuild -checkFirstLaunchStatus >/dev/null 2>&1; then
		printf 'Xcode first-launch components/license: ready\n'
	else
		printf 'Xcode first-launch components/license: not ready or status unavailable\n'
		add_warning "Run Xcode once and complete its license/component setup before building."
	fi
else
	printf 'Xcode: missing\n'
	add_missing "Full stable Xcode"
fi

if [[ -n "$developer_dir" ]]; then
	case "$developer_dir" in
		*CommandLineTools*)
			add_warning "xcode-select points to CommandLineTools rather than a full Xcode installation."
			;;
		*[Bb]eta*)
			add_warning "xcode-select points to a beta Xcode; use the latest installed stable Xcode."
			;;
	esac
fi

printf 'Installed Xcode applications:\n'
found_xcode_app=false
for xcode_app in /Applications/Xcode*.app; do
	if [[ ! -d "$xcode_app" ]]; then
		continue
	fi
	found_xcode_app=true
	xcode_version="$(/usr/libexec/PlistBuddy -c 'Print :CFBundleShortVersionString' "${xcode_app}/Contents/Info.plist" 2>/dev/null || printf 'unknown')"
	xcode_build="$(/usr/libexec/PlistBuddy -c 'Print :ProductBuildVersion' "${xcode_app}/Contents/version.plist" 2>/dev/null || printf 'unknown')"
	printf '  %s: version %s, build %s\n' "$xcode_app" "$xcode_version" "$xcode_build"
done
if [[ "$found_xcode_app" == false ]]; then
	printf '  none found under /Applications\n'
fi

if has_command xcrun; then
	printf 'iPhoneOS SDK: %s\n' "$(xcrun --sdk iphoneos --show-sdk-version 2>/dev/null || printf 'unavailable')"
	swift_output="$(xcrun swift --version 2>&1 || true)"
	swift_version="$(printf '%s\n' "$swift_output" | sed -n '/[Ss]wift version/p' | first_line)"
	printf 'Swift: %s\n' "${swift_version:-unavailable}"
else
	printf 'iPhoneOS SDK: unavailable\n'
	printf 'Swift: unavailable\n'
	add_missing "xcrun / Swift toolchain"
fi

section ".NET"
if has_command dotnet; then
	printf 'dotnet executable: %s\n' "$(command -v dotnet)"
	printf 'Installed SDKs:\n'
	dotnet_sdks="$(dotnet --list-sdks 2>&1 || true)"
	if [[ -n "$dotnet_sdks" ]]; then
		printf '%s\n' "$dotnet_sdks" | sed 's/^/  /'
	else
		printf '  none reported\n'
	fi
	if [[ -z "$(printf '%s\n' "$dotnet_sdks" | sed -n '/^10\./p' | first_line)" ]]; then
		add_missing ".NET 10 SDK (the projects currently target net10.0)"
	fi
else
	printf 'dotnet: missing\n'
	add_missing ".NET 10 SDK"
fi

section "Node and pnpm"
if has_command node; then
	node_version="$(node --version 2>&1 || true)"
	printf 'Node: %s (%s)\n' "${node_version:-unknown}" "$(command -v node)"
	node_major="${node_version#v}"
	node_major="${node_major%%.*}"
	if [[ "$node_major" =~ ^[0-9]+$ ]] && (( node_major < 22 )); then
		add_warning "GitHub Actions uses Node 22; installed Node is ${node_version}."
	fi
else
	printf 'Node: missing\n'
	add_missing "Node.js (CI currently uses Node 22)"
fi

if has_command pnpm; then
	printf 'pnpm: %s (%s)\n' "$(pnpm --version 2>&1 || printf 'unknown')" "$(command -v pnpm)"
else
	printf 'pnpm: missing\n'
	add_missing "pnpm"
fi

section "Docker"
if has_command docker; then
	printf 'Docker CLI: %s\n' "$(docker --version 2>&1 || printf 'version unavailable')"
	docker_client="$(docker version --format 'client={{.Client.Os}}/{{.Client.Arch}} version={{.Client.Version}}' 2>/dev/null || true)"
	if [[ -n "$docker_client" ]]; then
		printf '%s\n' "$docker_client"
	else
		printf 'Docker client architecture: unavailable\n'
	fi
	docker_server="$(docker info --format 'server={{.OSType}}/{{.Architecture}}' 2>/dev/null || true)"
	if [[ -n "$docker_server" ]]; then
		printf '%s\n' "$docker_server"
	else
		printf 'Docker daemon: unavailable or not running\n'
		add_warning "Docker is useful for the repository's Linux/GNU-oriented web build, but its daemon is unavailable."
	fi
else
	printf 'Docker: missing\n'
	add_warning "Docker is not used by the current Makefile, but a pinned Linux container is recommended for reproducible web builds on Apple Silicon."
fi

section "Build and source-control tools"
if has_command git; then
	printf 'Git: %s (%s)\n' "$(git --version 2>&1 || printf 'unknown')" "$(command -v git)"
else
	printf 'Git: missing\n'
	add_missing "Git"
fi

for required_tool in make wget unzip realpath; do
	if has_command "$required_tool"; then
		printf '%s: %s\n' "$required_tool" "$(command -v "$required_tool")"
	else
		printf '%s: missing\n' "$required_tool"
		add_missing "$required_tool (used by the current Makefile/scripts)"
	fi
done

if has_command mono; then
	printf 'Mono: '
	mono --version 2>&1 | first_line
else
	printf 'Mono: missing\n'
	add_warning "README.md currently lists mono-devel as a web-build prerequisite."
fi

if sed --version >/dev/null 2>&1; then
	printf 'sed: GNU-compatible (%s)\n' "$(command -v sed)"
elif has_command gsed; then
	printf 'sed: BSD default; GNU sed available as %s\n' "$(command -v gsed)"
	add_warning "The Makefile invokes sed, not gsed; its current sed -i syntax is GNU-specific."
else
	printf 'sed: BSD/default (%s); GNU sed not found\n' "$(command -v sed 2>/dev/null || printf 'missing')"
	add_warning "The current Makefile uses GNU sed -i syntax and is not directly portable to default macOS sed."
fi

if split --version >/dev/null 2>&1; then
	printf 'split: GNU-compatible (%s)\n' "$(command -v split)"
elif has_command gsplit; then
	printf 'split: BSD default; GNU split available as %s\n' "$(command -v gsplit)"
	add_warning "The Makefile invokes split, not gsplit; verify its -d numeric suffix behavior."
else
	printf 'split: BSD/default (%s); GNU split not found\n' "$(command -v split 2>/dev/null || printf 'missing')"
	add_warning "The current Makefile uses GNU-oriented split -d options; use a pinned Linux build or make the step portable."
fi

section "Disk space"
df -h "$REPO_ROOT" 2>&1

section "Rosetta 2"
if [[ "$machine_arch" == "arm64" ]]; then
	if pkgutil --pkg-info com.apple.pkg.RosettaUpdateAuto >/dev/null 2>&1 ||
		[[ -e /Library/Apple/usr/share/rosetta/rosetta ]]; then
		printf 'Rosetta 2: installed\n'
	else
		printf 'Rosetta 2: not detected\n'
		add_warning "Rosetta is only needed if a required downloaded host tool is x86_64-only; the statics archives still need architecture verification."
	fi
else
	printf 'Rosetta 2: not applicable on %s\n' "$machine_arch"
fi

section "Repository-specific observations"
printf 'Repository root: %s\n' "$REPO_ROOT"
if [[ -f "${REPO_ROOT}/loader/CelesteLoader.csproj" ]]; then
	target_framework="$(sed -n 's:.*<TargetFramework>\([^<]*\)</TargetFramework>.*:\1:p' "${REPO_ROOT}/loader/CelesteLoader.csproj" | first_line)"
	printf 'Loader TargetFramework: %s\n' "${target_framework:-unavailable}"
else
	printf 'Loader project: missing\n'
	add_missing "loader/CelesteLoader.csproj"
fi

if [[ ! -d "${REPO_ROOT}/nuget/microsoft.netcore.app.runtime.mono.multithread.browser-wasm" ]]; then
	add_warning "replaceruntime.sh expects a repository-local nuget runtime-pack directory, but it is absent; the current Makefile does not create it."
fi

if [[ ! -d "${REPO_ROOT}/frontend/dist" ]]; then
	printf 'Current release output: frontend/dist is absent (expected in a fresh clone)\n'
else
	printf 'Current release output: frontend/dist exists\n'
fi

section "Readiness summary"
if (( ${#missing[@]} == 0 )); then
	printf 'Obvious required tools: present\n'
else
	printf 'Obvious missing requirements:\n'
	for item in "${missing[@]}"; do
		printf '  - %s\n' "$item"
	done
fi

if (( ${#warnings[@]} > 0 )); then
	printf 'Warnings / items to verify:\n'
	for item in "${warnings[@]}"; do
		printf '  - %s\n' "$item"
	done
else
	printf 'Warnings / items to verify: none detected\n'
fi

printf '\nDiagnostic only: no packages, SDKs, workloads, licenses, or settings were changed.\n'
