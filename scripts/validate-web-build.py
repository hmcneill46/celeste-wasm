#!/usr/bin/env python3
"""Validate a complete Webleste release without starting a browser."""

from __future__ import annotations

import argparse
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import sys
from urllib.parse import unquote, urlsplit


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


class IndexReferences(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.references: list[str] = []

    def handle_starttag(self, _tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name in {"src", "href"} and value:
                self.references.append(value)


def local_reference(value: str) -> str | None:
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or value.startswith(("data:", "#", "mailto:")):
        return None
    return unquote(parsed.path)


def verify_index(release: Path) -> None:
    parser = IndexReferences()
    parser.feed((release / "index.html").read_text(encoding="utf-8"))
    for reference in parser.references:
        local = local_reference(reference)
        if local is None or not local:
            continue
        path = release / local.lstrip("/")
        require(path.is_file(), f"index.html reference is absent: {reference}")


def verify_source_maps(release: Path, manifest: dict) -> None:
    pattern = re.compile(r"(?:#|@)\s*sourceMappingURL=([^\s*]+)")
    allowed = {
        (item["file"], item["sourceMap"])
        for item in manifest.get("intentionallyExcludedSourceMaps", [])
    }
    observed_missing: set[tuple[str, str]] = set()
    for path in release.rglob("*"):
        if not path.is_file() or path.suffix not in {".js", ".css", ".mjs"}:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for match in pattern.finditer(text):
            reference = local_reference(match.group(1))
            if reference is not None:
                if not (path.parent / reference).is_file():
                    item = (path.relative_to(release).as_posix(), reference)
                    observed_missing.add(item)
                    require(
                        manifest.get("sourceMapsIncluded") is False
                        and item in allowed,
                        f"missing source map is not explicitly excluded: "
                        f"{item[0]} -> {item[1]}",
                    )
    require(
        observed_missing == allowed,
        "manifest source-map exclusions differ from actual missing references",
    )


def verify_no_host_leaks(release: Path) -> None:
    forbidden = (
        re.compile(rb"/Users/harrymcneill/"),
        re.compile(rb"\.cache/codex-runtimes"),
        re.compile(rb"https?://(?:localhost|127\.0\.0\.1|0\.0\.0\.0)(?::\d+)?"),
    )
    for path in release.rglob("*"):
        if not path.is_file():
            continue
        data = path.read_bytes()
        for pattern in forbidden:
            require(
                pattern.search(data) is None,
                f"forbidden host/development path in {path}: {pattern.pattern!r}",
            )


def verify_proprietary_absent(release: Path) -> None:
    forbidden_names = {"celeste.exe", "customceleste.dll", ".contentexists"}
    archive_suffixes = {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z"}
    for path in release.rglob("*"):
        relative = path.relative_to(release)
        require(
            path.name.lower() not in forbidden_names,
            f"proprietary game file found: {relative}",
        )
        require(
            not relative.parts
            or relative.parts[0].lower() not in {"content", "mods", "saves"},
            f"staged game-content tree found: {relative}",
        )
        if path.is_file():
            require(
                not (
                    path.name.lower().endswith(".celeste")
                    or ".celeste." in path.name.lower()
                ),
                f"Celeste save file must not be bundled: {relative}",
            )
            require(
                path.suffix.lower() != ".bank",
                f"FMOD bank must not be bundled: {relative}",
            )
            require(
                path.suffix.lower() not in archive_suffixes,
                f"release archive/staged import must not be bundled: {relative}",
            )


def embedded_boot_config(framework: Path) -> dict:
    boot_files = sorted(framework.glob("dotnet.boot.*"))
    require(
        len(boot_files) <= 1,
        f"expected at most one standalone .NET boot config, found {boot_files}",
    )
    if boot_files:
        return json.loads(boot_files[0].read_text(encoding="utf-8"))

    # .NET 10 embeds the boot configuration into dotnet.js rather than
    # publishing a separate dotnet.boot.* file. The comments are stable
    # delimiters emitted by the SDK and let us parse the config as strict JSON.
    dotnet_js = (framework / "dotnet.js").read_text(encoding="utf-8")
    start_marker = "/*json-start*/"
    end_marker = "/*json-end*/"
    require(
        dotnet_js.count(start_marker) == 1 and dotnet_js.count(end_marker) == 1,
        "expected exactly one embedded .NET boot configuration in dotnet.js",
    )
    start = dotnet_js.index(start_marker) + len(start_marker)
    end = dotnet_js.index(end_marker, start)
    config = json.loads(dotnet_js[start:end])
    require(isinstance(config, dict), "embedded .NET boot config is not an object")
    return config


def verify_boot_references(release: Path, framework: Path) -> None:
    config = embedded_boot_config(framework)
    resources = config.get("resources")
    require(isinstance(resources, dict), ".NET boot config has no resources object")

    for group in (
        "coreAssembly",
        "assembly",
        "jsModuleWorker",
        "jsModuleNative",
        "jsModuleRuntime",
        "icu",
    ):
        entries = resources.get(group, [])
        require(isinstance(entries, list), f"boot resource group is not a list: {group}")
        for entry in entries:
            require(isinstance(entry, dict), f"invalid boot resource in {group}")
            name = entry.get("name")
            require(isinstance(name, str) and name, f"boot resource has no name: {group}")
            require(
                (framework / name).is_file(),
                f"boot resource is absent ({group}): {name}",
            )

    wasm_entries = resources.get("wasmNative", [])
    require(len(wasm_entries) == 1, "boot config must name exactly one native Wasm")
    wasm_name = wasm_entries[0].get("name")
    require(
        isinstance(wasm_name, str)
        and re.fullmatch(r"dotnet\.native\..+\.wasm", wasm_name) is not None,
        "boot config native Wasm name is unexpected",
    )
    require(
        next(framework.glob(wasm_name + "[0-9]"), None) is not None,
        "boot native Wasm has no split fragments",
    )

    for group in ("modulesAfterConfigLoaded", "modulesAfterRuntimeReady"):
        entries = resources.get(group, [])
        require(isinstance(entries, list), f"boot resource group is not a list: {group}")
        for entry in entries:
            name = entry.get("name") if isinstance(entry, dict) else None
            require(isinstance(name, str) and name, f"invalid module in {group}")
            candidate = (framework / name).resolve()
            require(
                candidate.is_relative_to(release) and candidate.is_file(),
                f"boot module is absent or escapes the release ({group}): {name}",
            )

    initializers = resources.get("libraryInitializers", [])
    require(
        isinstance(initializers, list),
        "boot resource group is not a list: libraryInitializers",
    )
    for entry in initializers:
        name = entry.get("name") if isinstance(entry, dict) else None
        require(isinstance(name, str) and name, "invalid library initializer")
        candidate = (release / name).resolve()
        require(
            candidate.is_relative_to(release) and candidate.is_file(),
            f"boot library initializer is absent or escapes the release: {name}",
        )

    require(
        next(framework.glob("*.dll"), None) is not None
        or next(framework.glob("*.webcil"), None) is not None,
        "no managed assemblies/WebCIL resources were published",
    )


def verify_runtime_patches(release: Path, manifest: dict) -> None:
    framework = release / "_framework"
    native_files = sorted(framework.glob("dotnet.native.*.js"))
    runtime_files = sorted(framework.glob("dotnet.runtime.*.js"))
    require(len(native_files) == 1, f"expected one native JS file, found {native_files}")
    require(len(runtime_files) == 1, f"expected one runtime JS file, found {runtime_files}")
    native = native_files[0].read_text(encoding="utf-8")
    runtime = runtime_files[0].read_text(encoding="utf-8")
    canvas = (
        'var offscreenCanvases={};if(globalThis.window&&'
        '!window.TRANSFERRED_CANVAS){transferredCanvasNames=[".canvas"];'
        "window.TRANSFERRED_CANVAS=true;}"
    )
    require(native.count(canvas) == 1, "canvas-transfer patch count is not exactly 1")
    old_canvas = re.compile(
        r"var offscreenCanvases ?= ?\{\};"
        r"(?!if\(globalThis\.window&&"
        r"!window\.TRANSFERRED_CANVAS\))"
    )
    require(
        old_canvas.search(native) is None,
        "unpatched canvas-transfer form remains",
    )
    require(
        native.count("return runMainThreadEmAsm(code,sigPtr,argbuf,1)") == 1,
        "FMOD main-thread proxy patch count is not exactly 1",
    )
    require(
        "return runEmAsmFunction(code,sigPtr,argbuf)" not in native,
        "unpatched FMOD EM_ASM call remains",
    )
    require(
        runtime.count("this.appendULeb(65535)") == 1,
        "ULEB-limit patch count is not exactly 1",
    )
    require("this.appendULeb(32768)" not in runtime, "old ULEB limit remains")
    pinvoke = manifest["generatedPatches"]["pinvoke"]
    require(pinvoke["kind"] == "pinvoke-table", "P/Invoke patch report is absent")
    require(
        {
            item["from"]: item["replacementCount"]
            for item in pinvoke["patches"]
        }
        == {"Celeste_Wasm_mm": 8, "Celeste.Wasm.mm": 9},
        "P/Invoke patch report has unexpected source counts",
    )
    require(
        sum(item["replacementCount"] for item in pinvoke["patches"]) > 0,
        "P/Invoke patch report records no replacements",
    )
    require(
        re.fullmatch(r"[0-9a-f]{64}", pinvoke["originalSha256"]) is not None
        and re.fullmatch(r"[0-9a-f]{64}", pinvoke["postPatchSha256"]) is not None,
        "P/Invoke patch hashes are invalid",
    )


def verify_split(release: Path, manifest: dict) -> None:
    framework = release / "_framework"
    split = manifest["splitNativeWasm"]
    original = framework / split["originalName"]
    require(not original.exists(), f"unsplit native Wasm remains: {original}")
    digest = hashlib.sha256()
    size = 0
    expected_names = []
    for fragment in split["fragments"]:
        path = framework / fragment["name"]
        expected_names.append(path.name)
        require(path.is_file(), f"split fragment is absent: {path.name}")
        require(path.stat().st_size == fragment["size"], f"wrong size: {path.name}")
        require(sha256(path) == fragment["sha256"], f"wrong hash: {path.name}")
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
                size += len(block)
    require(size == split["originalSize"], "reconstructed native Wasm size differs")
    require(
        digest.hexdigest() == split["originalSha256"],
        "split fragments do not reconstruct the recorded native Wasm hash",
    )
    require(
        not (framework / split["missingFragmentProbe"]).exists(),
        "missing-fragment probe unexpectedly exists",
    )
    actual = {
        path.name
        for path in framework.iterdir()
        if re.fullmatch(re.escape(split["originalName"]) + r"\d+", path.name)
    }
    require(actual == set(expected_names), "split fragment set differs from manifest")


def verify_mime_map(release: Path) -> None:
    mime = json.loads((release / "mime-types.json").read_text(encoding="utf-8"))
    expected = {
        ".html": "text/html; charset=utf-8",
        ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".json": "application/json; charset=utf-8",
        ".wasm": "application/wasm",
        ".wasm-fragment": "application/wasm",
        ".wasm0": "application/wasm",
        ".wasm1": "application/wasm",
        ".dll": "application/octet-stream",
        ".dat": "application/octet-stream",
        ".woff2": "font/woff2",
        ".png": "image/png",
    }
    for suffix, value in expected.items():
        require(mime.get(suffix) == value, f"MIME mapping differs for {suffix}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("release", type=Path)
    args = parser.parse_args()
    release = args.release.resolve()
    require(release.is_dir(), f"release directory does not exist: {release}")
    require((release / "index.html").is_file(), "index.html is absent")
    require((release / "assets").is_dir(), "frontend assets directory is absent")
    framework = release / "_framework"
    require(framework.is_dir(), "_framework directory is absent")
    require((framework / "dotnet.js").is_file(), "_framework/dotnet.js is absent")
    manifest_path = release / "build-manifest.json"
    require(manifest_path.is_file(), "build-manifest.json is absent")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    require(manifest["targetFramework"] == "net10.0", "manifest target is not net10.0")
    for feature in (
        "aotEnabled",
        "threadsEnabled",
        "simdEnabled",
        "wasmExceptionHandlingEnabled",
        "offscreenCanvasLinked",
        "proprietaryContentScanPassed",
    ):
        require(manifest.get(feature) is True, f"manifest feature is not enabled: {feature}")

    verify_index(release)
    verify_boot_references(release, framework)
    verify_source_maps(release, manifest)
    verify_no_host_leaks(release)
    verify_proprietary_absent(release)
    verify_runtime_patches(release, manifest)
    verify_split(release, manifest)
    verify_mime_map(release)

    for relative, expected_hash in manifest["criticalFileHashes"].items():
        path = release / relative
        require(path.is_file(), f"critical file is absent: {relative}")
        require(sha256(path) == expected_hash, f"critical file hash differs: {relative}")
    files = [path for path in release.rglob("*") if path.is_file()]
    require(len(files) == manifest["releaseFileCount"], "release file count differs")
    require(
        sum(path.stat().st_size for path in files)
        == manifest["totalUncompressedReleaseSize"],
        "release byte size differs",
    )
    print(
        f"Validated Webleste release: {release}\n"
        f"  files: {len(files)}\n"
        f"  bytes: {manifest['totalUncompressedReleaseSize']}\n"
        f"  fragments: {len(manifest['splitNativeWasm']['fragments'])}\n"
        "  proprietary content: absent\n"
        "  runtime patches: verified"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, KeyError, json.JSONDecodeError) as error:
        print(f"validate-web-build: {error}", file=sys.stderr)
        raise SystemExit(1)
