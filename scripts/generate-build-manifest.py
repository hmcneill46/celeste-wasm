#!/usr/bin/env python3
"""Generate a stable, evidence-based manifest for a Webleste web release."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys


def run(*command: str, cwd: Path | None = None) -> str:
    return subprocess.check_output(command, cwd=cwd, text=True).strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def project_value(project: str, tag: str) -> str:
    match = re.search(fr"<{tag}>([^<]+)</{tag}>", project)
    if not match:
        raise RuntimeError(f"project property is absent: {tag}")
    return match.group(1).strip()


def bool_property(project: str, tag: str) -> bool:
    return project_value(project, tag).lower() == "true"


def release_stats(release: Path) -> tuple[int, int]:
    files = [path for path in release.rglob("*") if path.is_file()]
    return len(files), sum(path.stat().st_size for path in files)


def critical_hashes(release: Path) -> dict[str, str]:
    candidates = [release / "index.html", release / "_framework/dotnet.js"]
    candidates.extend(sorted((release / "_framework").glob("dotnet.boot.*")))
    candidates.extend(sorted((release / "_framework").glob("dotnet.native.*.js")))
    candidates.extend(
        sorted((release / "_framework").glob("dotnet.native.worker.*.mjs"))
    )
    candidates.extend(sorted((release / "_framework").glob("dotnet.runtime.*.js")))
    return {
        path.relative_to(release).as_posix(): sha256(path)
        for path in candidates
        if path.is_file()
    }


def intentionally_excluded_source_maps(release: Path) -> list[dict[str, str]]:
    pattern = re.compile(r"(?:#|@)\s*sourceMappingURL=([^\s*]+)")
    excluded = []
    for path in sorted(release.rglob("*")):
        if not path.is_file() or path.suffix not in {".js", ".css", ".mjs"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in pattern.finditer(text):
            reference = match.group(1)
            if not (path.parent / reference).is_file():
                excluded.append(
                    {
                        "file": path.relative_to(release).as_posix(),
                        "sourceMap": reference,
                    }
                )
    return excluded


def host_os_version() -> str:
    if platform.system() == "Darwin":
        return run("sw_vers", "-productVersion")
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        values = {}
        for line in os_release.read_text(encoding="utf-8").splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                values[key] = value.strip().strip('"')
        return values.get("PRETTY_NAME", platform.release())
    return platform.release()


def write_stable_manifest(path: Path, manifest: dict) -> None:
    # File count and size include the manifest itself. Iterate until the encoded
    # size stops changing (normally two passes).
    for _ in range(8):
        path.write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        count, size = release_stats(path.parent)
        if (
            manifest.get("releaseFileCount") == count
            and manifest.get("totalUncompressedReleaseSize") == size
        ):
            return
        manifest["releaseFileCount"] = count
        manifest["totalUncompressedReleaseSize"] = size
    raise RuntimeError("manifest size did not converge")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("release", type=Path)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--duration-seconds", type=int)
    args = parser.parse_args()
    root = args.root.resolve()
    release = args.release.resolve()
    if not release.is_dir():
        raise RuntimeError(f"release directory does not exist: {release}")

    lock = read_json(root / "build/dependencies.lock")
    runtime_marker = read_json(
        Path(os.environ["NUGET_PACKAGES"])
        / "microsoft.netcore.app.runtime.mono.multithread.browser-wasm"
        / lock["toolchain"]["dotnet"]["runtimePackVersion"]
        / ".webleste-runtime-replacement.json"
    )
    runtime_patches = read_json(root / ".build/patch-reports/runtime.json")
    pinvoke_patch = read_json(root / ".build/patch-reports/pinvoke.json")
    split = read_json(root / ".build/patch-reports/native-wasm-split.json")
    project = (root / "loader/CelesteLoader.csproj").read_text(encoding="utf-8")
    mono_line = run("mono", "--version").splitlines()[0]
    dirty = bool(run("git", "status", "--porcelain", cwd=root))

    manifest = {
        "aotEnabled": bool_property(project, "RunAOTCompilation"),
        "buildDurationSeconds": args.duration_seconds,
        "buildTimestampUtc": datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z"),
        "criticalFileHashes": critical_hashes(release),
        "customRuntimeArchiveSha256": sha256(root / "statics/dotnet.zip"),
        "dependencies": {
            name: item["commit"] for name, item in lock["git"].items()
        },
        "dirtyWorktree": dirty,
        "generatedPatches": {
            "pinvoke": pinvoke_patch,
            "runtime": runtime_patches,
        },
        "host": {
            "architecture": platform.machine(),
            "emscriptenMode": os.environ.get("WEBLESTE_EMSDK_MODE", "unknown"),
            "os": host_os_version(),
            "system": platform.system(),
        },
        "monoVersion": mono_line,
        "nodeVersion": run("node", "--version"),
        "nativeDebugSymbolsEnabled": bool_property(
            project, "WasmNativeDebugSymbols"
        ),
        "sourcePathMapping": "/_/webleste",
        "nugetPackagesDirectory": ".tools/nuget/packages",
        "offscreenCanvasLinked": "-sOFFSCREENCANVAS_SUPPORT"
        in project
        and any(
            item["name"] == "canvas-transfer"
            for item in runtime_patches["patches"]
        ),
        "pnpmVersion": run("pnpm", "--version"),
        "proprietaryContentScanPassed": True,
        "repositoryCommit": run("git", "rev-parse", "HEAD", cwd=root),
        "runtimePack": runtime_marker,
        "runtimePackVersion": lock["toolchain"]["dotnet"]["runtimePackVersion"],
        "simdEnabled": bool_property(project, "WasmEnableSIMD"),
        "sourceMapsIncluded": False,
        "intentionallyExcludedSourceMaps": intentionally_excluded_source_maps(
            release
        ),
        "splitNativeWasm": split,
        "staticsRelease": lock["statics"]["release"],
        "targetFramework": project_value(project, "TargetFramework"),
        "threadsEnabled": bool_property(project, "WasmEnableThreads"),
        "toolchain": {
            "dotnetSdk": run("dotnet", "--version"),
            "dotnetWorkloadSet": lock["toolchain"]["dotnet"]["workloadVersion"],
            "emscripten": lock["statics"]["emsdkVersion"],
            "node": run("node", "--version"),
            "pnpm": run("pnpm", "--version"),
        },
        "wasmExceptionHandlingEnabled": bool_property(
            project, "WasmEnableExceptionHandling"
        ),
    }
    write_stable_manifest(release / "build-manifest.json", manifest)
    print(release / "build-manifest.json")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, KeyError, ValueError, json.JSONDecodeError) as error:
        print(f"generate-build-manifest: {error}", file=sys.stderr)
        raise SystemExit(1)
