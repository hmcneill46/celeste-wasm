#!/usr/bin/env bash

# Source this file from every web build helper. It intentionally does not
# modify ~/.zshrc, ~/.bashrc, or any machine-global configuration.

if [[ -n "${BASH_SOURCE[0]:-}" ]]; then
	_WEBLESTE_ENV_SOURCE="${BASH_SOURCE[0]}"
else
	_WEBLESTE_ENV_SOURCE="$0"
fi

WEBLESTE_ROOT="$(cd -- "$(dirname -- "$_WEBLESTE_ENV_SOURCE")/.." && pwd -P)"
export WEBLESTE_ROOT
unset _WEBLESTE_ENV_SOURCE

export WEBLESTE_TOOLS_DIR="${WEBLESTE_TOOLS_DIR:-$WEBLESTE_ROOT/.tools}"
export DOTNET_ROOT="$WEBLESTE_TOOLS_DIR/dotnet"
export DOTNET_CLI_HOME="$WEBLESTE_TOOLS_DIR/dotnet-home"
export DOTNET_SKIP_FIRST_TIME_EXPERIENCE=1
export DOTNET_NOLOGO=1
export DOTNET_CLI_TELEMETRY_OPTOUT=1
export DOTNET_MULTILEVEL_LOOKUP=0
export NUGET_PACKAGES="$WEBLESTE_TOOLS_DIR/nuget/packages"
export NUGET_HTTP_CACHE_PATH="$WEBLESTE_TOOLS_DIR/nuget/http-cache"
export COREPACK_HOME="$WEBLESTE_TOOLS_DIR/corepack"
export PNPM_HOME="$WEBLESTE_TOOLS_DIR/pnpm"
export PNPM_STORE_DIR="$WEBLESTE_TOOLS_DIR/pnpm-store"
export PYTHONPYCACHEPREFIX="$WEBLESTE_TOOLS_DIR/python-cache"
export EMSDK_QUIET=1

export LANG=C
export LC_ALL=C
export TZ=UTC

PATH="$WEBLESTE_TOOLS_DIR/node/bin:$PNPM_HOME:$DOTNET_ROOT:$PATH"
export PATH

webleste_lock_value() {
	local dotted_path="${1:?lock path required}"
	python3 - "$WEBLESTE_ROOT/build/dependencies.lock" "$dotted_path" <<'PY'
import json
import sys

path, dotted = sys.argv[1:]
with open(path, encoding="utf-8") as handle:
    value = json.load(handle)
for part in dotted.split("."):
    value = value[part]
if isinstance(value, bool):
    print("true" if value else "false")
else:
    print(value)
PY
}

webleste_web_workload_ready() {
	local version host_suffix pack
	version="$(webleste_lock_value toolchain.dotnet.runtimePackVersion)"
	case "$(uname -s):$(uname -m)" in
		Darwin:arm64) host_suffix="osx-arm64" ;;
		Linux:x86_64) host_suffix="linux-x64" ;;
		*) return 1 ;;
	esac

	dotnet workload list 2>/dev/null |
		awk '{print $1}' | grep -Fxq wasm-tools || return 1
	for pack in \
		"Microsoft.NET.Runtime.WebAssembly.Sdk" \
		"Microsoft.NET.Runtime.MonoAOTCompiler.Task" \
		"Microsoft.NET.Runtime.MonoTargets.Sdk" \
		"Microsoft.NETCore.App.Runtime.Mono.browser-wasm" \
		"Microsoft.NETCore.App.Runtime.AOT.${host_suffix}.Cross.browser-wasm" \
		"Microsoft.NET.Runtime.Emscripten.3.1.56.Cache.${host_suffix}" \
		"Microsoft.NET.Runtime.Emscripten.3.1.56.Node.${host_suffix}" \
		"Microsoft.NET.Runtime.Emscripten.3.1.56.Python.${host_suffix}" \
		"Microsoft.NET.Runtime.Emscripten.3.1.56.Sdk.${host_suffix}"; do
		[[ -d "$DOTNET_ROOT/packs/$pack/$version" ]] || return 1
	done
}
