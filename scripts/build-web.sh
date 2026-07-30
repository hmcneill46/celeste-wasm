#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=web-env.sh
source "$SCRIPT_DIR/web-env.sh"

mode="clean"
case "${1:-}" in
	"") ;;
	--clean) mode="clean" ;;
	--incremental) mode="incremental" ;;
	*)
		printf 'Usage: %s [--clean|--incremental]\n' "$0" >&2
		exit 2
		;;
esac

started_at="$(date +%s)"
lock="$WEBLESTE_ROOT/build/dependencies.lock"
build_dir="$WEBLESTE_ROOT/.build"
framework_public="$WEBLESTE_ROOT/frontend/public/_framework"
content_public="$WEBLESTE_ROOT/frontend/public/_content"
publish_root="$WEBLESTE_ROOT/loader/bin/Release/net10.0/publish"
publish_wwwroot="$publish_root/wwwroot"
publish_framework="$publish_wwwroot/_framework"
artifact_parent="$WEBLESTE_ROOT/artifacts"
artifact="$artifact_parent/webleste-web"
stage="$artifact_parent/.webleste-web.stage.$$"

fail() {
	printf 'build-web: %s\n' "$*" >&2
	exit 1
}

remove_generated() {
	local target="$1"
	case "$target" in
		"$WEBLESTE_ROOT"/.build | \
		"$WEBLESTE_ROOT"/artifacts/webleste-web | \
		"$WEBLESTE_ROOT"/frontend/dist | \
		"$WEBLESTE_ROOT"/frontend/public/_framework | \
		"$WEBLESTE_ROOT"/frontend/public/_content | \
		"$WEBLESTE_ROOT"/node_modules | \
		"$WEBLESTE_ROOT"/loader/bin | "$WEBLESTE_ROOT"/loader/obj | \
		"$WEBLESTE_ROOT"/loader/bin/Release/net10.0/publish | \
		"$WEBLESTE_ROOT"/patcher/bin | "$WEBLESTE_ROOT"/patcher/obj | \
		"$WEBLESTE_ROOT"/corefier/bin | "$WEBLESTE_ROOT"/corefier/obj | \
		"$WEBLESTE_ROOT"/Steamworks/bin | "$WEBLESTE_ROOT"/Steamworks/obj | \
		"$WEBLESTE_ROOT"/artifacts/.webleste-web.stage.* | \
		"$WEBLESTE_ROOT"/artifacts/webleste-web.previous | \
		"$NUGET_PACKAGES"/microsoft.netcore.app.runtime.mono.multithread.browser-wasm/*)
			rm -rf -- "$target"
			;;
		*) fail "refusing to clean unexpected path: $target" ;;
	esac
}

if [[ "$mode" == "clean" ]]; then
	printf 'Cleaning generated release state (verified downloads/toolchains are retained).\n'
	for generated in \
		"$build_dir" \
		"$artifact" \
		"$WEBLESTE_ROOT/frontend/dist" \
		"$framework_public" \
		"$content_public" \
		"$WEBLESTE_ROOT/node_modules" \
		"$WEBLESTE_ROOT/loader/bin" \
		"$WEBLESTE_ROOT/loader/obj" \
		"$WEBLESTE_ROOT/patcher/bin" \
		"$WEBLESTE_ROOT/patcher/obj" \
		"$WEBLESTE_ROOT/corefier/bin" \
		"$WEBLESTE_ROOT/corefier/obj" \
		"$WEBLESTE_ROOT/Steamworks/bin" \
		"$WEBLESTE_ROOT/Steamworks/obj"; do
		remove_generated "$generated"
	done
	for stale_release in \
		"$artifact_parent"/.webleste-web.stage.* \
		"$artifact_parent"/webleste-web.previous; do
		[[ -e "$stale_release" ]] || continue
		remove_generated "$stale_release"
	done
	runtime_version="$(webleste_lock_value toolchain.dotnet.runtimePackVersion)"
	runtime_pack="$NUGET_PACKAGES/microsoft.netcore.app.runtime.mono.multithread.browser-wasm/$runtime_version"
	if [[ -e "$runtime_pack" ]]; then
		remove_generated "$runtime_pack"
	fi
else
	printf 'Incremental mode: reusing generated state only after each input is revalidated.\n'
fi

mkdir -p "$build_dir/patch-reports" "$artifact_parent"
rm -rf -- "$stage"

expected_node="v$(webleste_lock_value toolchain.node.version)"
expected_pnpm="$(webleste_lock_value toolchain.pnpm.version)"
expected_dotnet="$(webleste_lock_value toolchain.dotnet.sdkVersion)"
[[ "$(node --version)" == "$expected_node" ]] ||
	fail "Node mismatch: expected $expected_node, got $(node --version)"
[[ "$(pnpm --version)" == "$expected_pnpm" ]] ||
	fail "pnpm mismatch: expected $expected_pnpm, got $(pnpm --version)"
[[ "$(dotnet --version)" == "$expected_dotnet" ]] ||
	fail ".NET mismatch: expected $expected_dotnet, got $(dotnet --version)"
[[ "$(command -v node)" == "$WEBLESTE_TOOLS_DIR/node/bin/node" ]] ||
	fail "Node did not resolve from the repository-local toolchain"
[[ "$(command -v dotnet)" == "$DOTNET_ROOT/dotnet" ]] ||
	fail ".NET did not resolve from the repository-local toolchain"

"$SCRIPT_DIR/fetch-web-dependencies.sh"
python3 -m unittest "$WEBLESTE_ROOT/tests/test_build_scripts.py"

printf 'Verifying pinned .NET workload in the repository-local SDK.\n'
webleste_web_workload_ready ||
	fail "pinned wasm-tools workload is incomplete; run scripts/bootstrap-web-toolchain.sh"
printf 'Restoring the pinned workload set for the complete project graph.\n'
dotnet workload restore "$WEBLESTE_ROOT/loader/CelesteLoader.csproj" \
	--skip-manifest-update
webleste_web_workload_ready ||
	fail "workload restore completed without the pinned wasm-tools host packs"

[[ -x "$WEBLESTE_ROOT/statics/emsdk/emscripten/emcc" ]] ||
	fail "custom statics emsdk is missing emscripten/emcc"
if [[ "$(uname -s):$(uname -m)" == "Darwin:arm64" ]]; then
	emscripten_pack_version="$(webleste_lock_value toolchain.dotnet.runtimePackVersion)"
	emscripten_sdk="$DOTNET_ROOT/packs/Microsoft.NET.Runtime.Emscripten.3.1.56.Sdk.osx-arm64/$emscripten_pack_version/tools"
	emscripten_node="$DOTNET_ROOT/packs/Microsoft.NET.Runtime.Emscripten.3.1.56.Node.osx-arm64/$emscripten_pack_version/tools/bin/node"
	[[ -x "$emscripten_sdk/bin/clang-19" ]] ||
		fail "matching Apple Silicon Emscripten SDK host pack is absent: $emscripten_sdk"
	[[ -x "$emscripten_node" ]] ||
		fail "matching Apple Silicon Emscripten Node host pack is absent: $emscripten_node"
	export EM_LLVM_ROOT="$emscripten_sdk/bin"
	export EM_BINARYEN_ROOT="$emscripten_sdk"
	export EM_NODE_JS="$emscripten_node"
	export WEBLESTE_EMSDK_BIN="$emscripten_sdk/bin/"
	export WEBLESTE_EMSDK_NODE="$emscripten_node"
	export WEBLESTE_EMSDK_MODE="custom-frozen-sources+dotnet-workload-osx-arm64-host-tools"
else
	export WEBLESTE_EMSDK_MODE="custom-frozen-linux-x64"
fi
if ! "$WEBLESTE_ROOT/statics/emsdk/emscripten/emcc" -v \
	>"$build_dir/emcc-version.txt" 2>&1; then
	printf '%s\n' "Custom Emscripten preflight failed:" >&2
	sed -n '1,20p' "$build_dir/emcc-version.txt" >&2
	fail "the pinned custom emsdk cannot execute on this host"
fi
python3 - "$build_dir/emsdk-probe.c" <<'PY'
from pathlib import Path
import sys
Path(sys.argv[1]).write_text("int main(void) { return 0; }\n", encoding="utf-8")
PY
if ! "$WEBLESTE_ROOT/statics/emsdk/emscripten/emcc" \
	"$build_dir/emsdk-probe.c" -r -o "$build_dir/emsdk-probe.o" \
	>>"$build_dir/emcc-version.txt" 2>&1; then
	sed -n '1,40p' "$build_dir/emcc-version.txt" >&2
	fail "the pinned custom Emscripten sources cannot compile/link with selected host tools"
fi
[[ -s "$build_dir/emsdk-probe.o" ]] ||
	fail "Emscripten host-tool probe did not produce a relocatable Wasm object"

printf 'Restoring NuGet packages into repository-local paths.\n'
dotnet restore "$WEBLESTE_ROOT/loader/CelesteLoader.csproj" \
	--disable-parallel

release_msbuild_properties=(
	-p:ContinuousIntegrationBuild=true
	-p:Deterministic=true
	-p:DebugSymbols=true
	-p:DebugType=portable
	"-p:PathMap=$WEBLESTE_ROOT=/_/webleste"
)
if [[ "$mode" == "clean" ]]; then
	printf 'Recursively cleaning Release outputs for all project references.\n'
	dotnet clean "$WEBLESTE_ROOT/loader/CelesteLoader.csproj" \
		-c Release \
		--disable-build-servers \
		-v:minimal \
		"${release_msbuild_properties[@]}"
	printf 'Recreating restore state after the recursive clean.\n'
	dotnet restore "$WEBLESTE_ROOT/loader/CelesteLoader.csproj" \
		--disable-parallel
fi

runtime_version="$(webleste_lock_value toolchain.dotnet.runtimePackVersion)"
runtime_pack="$NUGET_PACKAGES/microsoft.netcore.app.runtime.mono.multithread.browser-wasm/$runtime_version"
[[ -d "$runtime_pack" ]] ||
	fail "restore did not create expected runtime pack $runtime_pack"
"$WEBLESTE_ROOT/replaceruntime.sh" --prepare
"$WEBLESTE_ROOT/replaceruntime.sh" --verify

printf 'Publishing loader (Release, AOT enabled).\n'
# Fingerprinted SDK outputs can change between publishes. Keeping the AOT/obj
# cache is useful in incremental mode, but the publish directory itself must be
# reconstructed so obsolete fingerprints cannot enter the release.
if [[ -e "$publish_root" ]]; then
	remove_generated "$publish_root"
fi
publish_arguments=(
	"$WEBLESTE_ROOT/loader/CelesteLoader.csproj"
	-c Release
	--no-restore
	--nodereuse:false
	-v:n
	"${release_msbuild_properties[@]}"
)
dotnet publish "${publish_arguments[@]}" 2>&1 | tee "$build_dir/dotnet-publish.log"

for marker in \
	"Verified Webleste custom runtime pack" \
	"Verified Webleste P/Invoke table mutation" \
	"AOT filter enabled"; do
	grep -Fq "$marker" "$build_dir/dotnet-publish.log" ||
		fail "required MSBuild target marker is absent: $marker"
done
[[ -d "$publish_framework" ]] ||
	fail "publish did not create $publish_framework"

rm -rf -- "$framework_public"
rm -rf -- "$content_public"
mkdir -p "$(dirname -- "$framework_public")"
cp -R "$publish_framework" "$framework_public"
if [[ -d "$publish_wwwroot/_content" ]]; then
	cp -R "$publish_wwwroot/_content" "$content_public"
fi

python3 "$SCRIPT_DIR/patch-generated-runtime.py" framework "$framework_public" \
	--report "$build_dir/patch-reports/runtime.json"
python3 "$SCRIPT_DIR/split-native-wasm.py" "$framework_public" \
	--report "$build_dir/patch-reports/native-wasm-split.json"

printf 'Installing the locked frontend dependency graph.\n'
pnpm install --frozen-lockfile --store-dir "$PNPM_STORE_DIR"
pnpm build
[[ -f "$WEBLESTE_ROOT/frontend/dist/index.html" ]] ||
	fail "Vite did not create frontend/dist/index.html"
[[ -d "$WEBLESTE_ROOT/frontend/dist/_framework" ]] ||
	fail "Vite output is missing _framework"

cp -R "$WEBLESTE_ROOT/frontend/dist" "$stage"
cp "$WEBLESTE_ROOT/build/mime-types.json" "$stage/mime-types.json"
duration="$(( $(date +%s) - started_at ))"
python3 "$SCRIPT_DIR/generate-build-manifest.py" "$stage" \
	--root "$WEBLESTE_ROOT" \
	--duration-seconds "$duration"
"$SCRIPT_DIR/validate-web-build.sh" "$stage"

python3 - "$stage" "$artifact" <<'PY'
from pathlib import Path
import os
import shutil
import sys

stage, destination = map(Path, sys.argv[1:])
backup = destination.with_name(destination.name + ".previous")
if backup.exists():
    shutil.rmtree(backup)
if destination.exists():
    os.replace(destination, backup)
try:
    os.replace(stage, destination)
except BaseException:
    if backup.exists():
        os.replace(backup, destination)
    raise
if backup.exists():
    shutil.rmtree(backup)
PY

"$SCRIPT_DIR/validate-web-build.sh" "$artifact"
printf '\nWebleste release build complete:\n'
printf '  Artifact: %s\n' "$artifact"
printf '  Duration: %ss\n' "$duration"
du -sh "$artifact"
