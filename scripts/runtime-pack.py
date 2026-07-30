#!/usr/bin/env python3
"""Transactionally replace and verify Webleste's restored browser-WASM pack."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys
import tempfile
import zipfile

PACKAGE_ID = "microsoft.netcore.app.runtime.mono.multithread.browser-wasm"
MARKER = ".webleste-runtime-replacement.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_lock(root: Path) -> dict:
    with (root / "build/dependencies.lock").open(encoding="utf-8") as handle:
        return json.load(handle)


def validate_archive(archive: Path) -> list[zipfile.ZipInfo]:
    if not archive.is_file():
        raise RuntimeError(f"custom runtime archive is absent: {archive}")
    with zipfile.ZipFile(archive) as bundle:
        infos = bundle.infolist()
        paths = [PurePosixPath(info.filename) for info in infos]
        if not paths or any(path.is_absolute() or ".." in path.parts for path in paths):
            raise RuntimeError("custom runtime archive contains an unsafe path")
        names = [info.filename.rstrip("/") for info in infos]
        if len(names) != len(set(names)):
            raise RuntimeError("custom runtime archive contains duplicate paths")
        roots = {path.parts[0] for path in paths if path.parts}
        if not roots.issubset({"data", "runtimes"}) or roots != {"data", "runtimes"}:
            raise RuntimeError(
                f"custom runtime archive roots changed unexpectedly: {sorted(roots)}"
            )
        required = {
            "data/PlatformManifest.txt",
            "data/RuntimeList.xml",
            "runtimes/browser-wasm/native/System.Private.CoreLib.dll",
            "runtimes/browser-wasm/native/src/emcc-link.rsp",
            "runtimes/browser-wasm/native/src/wasm-props.json",
        }
        files = {info.filename.rstrip("/") for info in infos if not info.is_dir()}
        missing = sorted(required - files)
        if missing:
            raise RuntimeError(
                "custom runtime archive layout is missing: " + ", ".join(missing)
            )
        if not any(
            name.startswith("runtimes/browser-wasm/native/")
            and name.endswith(".a")
            for name in files
        ):
            raise RuntimeError("custom runtime archive has no native static libraries")
        return infos


def verify_extracted(pack: Path, archive: Path, marker: dict, expected: dict) -> None:
    if marker.get("packageId") != PACKAGE_ID:
        raise RuntimeError("runtime replacement marker has the wrong package ID")
    for key in ("runtimePackVersion", "customRuntimeSha256", "staticsRelease"):
        if marker.get(key) != expected[key]:
            raise RuntimeError(
                f"runtime replacement marker {key} is {marker.get(key)!r}, "
                f"expected {expected[key]!r}"
            )
    checked = 0
    with zipfile.ZipFile(archive) as bundle:
        for info in bundle.infolist():
            if info.is_dir():
                continue
            destination = pack / PurePosixPath(info.filename)
            if not destination.is_file():
                raise RuntimeError(f"replaced runtime file is absent: {info.filename}")
            digest = hashlib.sha256()
            with bundle.open(info) as source:
                for block in iter(lambda: source.read(1024 * 1024), b""):
                    digest.update(block)
            if sha256(destination) != digest.hexdigest():
                raise RuntimeError(
                    f"replaced runtime file differs from archive: {info.filename}"
                )
            checked += 1
    if checked != marker.get("archiveFileCount"):
        raise RuntimeError(
            f"verified {checked} archive files, marker records "
            f"{marker.get('archiveFileCount')}"
        )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("prepare", "verify"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--nuget-packages", type=Path, required=True)
    args = parser.parse_args()

    root = args.root.resolve()
    lock = load_lock(root)
    runtime = lock["toolchain"]["dotnet"]
    statics = lock["statics"]
    version = runtime["runtimePackVersion"]
    archive = root / "statics/dotnet.zip"
    expected_hash = statics["assets"]["dotnet.zip"]["sha256"]
    actual_hash = sha256(archive) if archive.is_file() else ""
    if actual_hash != expected_hash:
        raise RuntimeError(
            f"custom runtime hash is {actual_hash or 'absent'}, expected {expected_hash}"
        )
    infos = validate_archive(archive)

    package_root = args.nuget_packages.resolve() / PACKAGE_ID
    pack = package_root / version
    if not pack.is_dir():
        raise RuntimeError(
            f"required restored runtime pack is absent: {pack}\n"
            "Run repository-local dotnet workload restore and dotnet restore first."
        )
    if pack.name != version:
        raise RuntimeError(f"runtime pack version mismatch: {pack.name} != {version}")

    marker_path = pack / MARKER
    expected = {
        "runtimePackVersion": version,
        "customRuntimeSha256": expected_hash,
        "staticsRelease": statics["release"],
    }
    if marker_path.is_file():
        with marker_path.open(encoding="utf-8") as handle:
            marker = json.load(handle)
        verify_extracted(pack, archive, marker, expected)
        print(
            f"Verified custom runtime pack {PACKAGE_ID}/{version}: "
            f"{marker['archiveFileCount']} files"
        )
        return 0
    if args.mode == "verify":
        raise RuntimeError(f"runtime pack is stock or unmarked: {pack}")

    required_stock_directories = (
        pack / "data",
        pack / "runtimes/browser-wasm/lib",
        pack / "runtimes/browser-wasm/native",
    )
    missing_stock = [
        str(path.relative_to(pack))
        for path in required_stock_directories
        if not path.is_dir()
    ]
    if missing_stock:
        raise RuntimeError(
            "restored stock runtime pack has an unexpected layout; missing: "
            + ", ".join(missing_stock)
        )

    backup_root = (
        root / ".tools/runtime-pack-backups" / f"{PACKAGE_ID}-{version}-stock"
    )
    if not backup_root.exists():
        backup_root.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(pack, backup_root, symlinks=True)
    elif (backup_root / MARKER).exists():
        raise RuntimeError(f"stock runtime backup is unexpectedly patched: {backup_root}")

    stage = Path(
        tempfile.mkdtemp(prefix=f".{version}.webleste-stage-", dir=package_root)
    )
    old = package_root / f".{version}.webleste-old-{os.getpid()}"
    try:
        shutil.rmtree(stage)
        shutil.copytree(pack, stage, symlinks=True)
        shutil.rmtree(stage / "data", ignore_errors=True)
        shutil.rmtree(stage / "runtimes/browser-wasm/lib", ignore_errors=True)
        shutil.rmtree(stage / "runtimes/browser-wasm/native", ignore_errors=True)
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(stage)
        marker = {
            "archiveFileCount": sum(not info.is_dir() for info in infos),
            "customRuntimeSha256": expected_hash,
            "packageId": PACKAGE_ID,
            "runtimePackVersion": version,
            "runtimeSourceTag": statics["runtimeSourceTag"],
            "staticsRelease": statics["release"],
        }
        with (stage / MARKER).open("w", encoding="utf-8") as handle:
            json.dump(marker, handle, indent=2, sort_keys=True)
            handle.write("\n")
        verify_extracted(stage, archive, marker, expected)

        os.replace(pack, old)
        try:
            os.replace(stage, pack)
        except BaseException:
            os.replace(old, pack)
            raise
        shutil.rmtree(old)
    finally:
        if stage.exists():
            shutil.rmtree(stage)
        if old.exists() and not pack.exists():
            os.replace(old, pack)

    print(
        f"Prepared custom runtime pack {PACKAGE_ID}/{version} transactionally "
        f"from statics release {statics['release']} ({expected_hash})"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, zipfile.BadZipFile, json.JSONDecodeError) as error:
        print(f"runtime-pack: {error}", file=sys.stderr)
        raise SystemExit(1)
