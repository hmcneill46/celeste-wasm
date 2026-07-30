#!/usr/bin/env python3
"""Split the generated native Wasm deterministically and verify reconstruction."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

CHUNK_SIZE = 20 * 1024 * 1024


def digest_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_report(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def verify_from_report(framework: Path, report: dict) -> None:
    digest = hashlib.sha256()
    total = 0
    expected_names = []
    for fragment in report["fragments"]:
        path = framework / fragment["name"]
        expected_names.append(path.name)
        if not path.is_file():
            raise RuntimeError(f"split fragment is absent: {path}")
        if path.stat().st_size != fragment["size"]:
            raise RuntimeError(f"split fragment size changed: {path}")
        if digest_file(path) != fragment["sha256"]:
            raise RuntimeError(f"split fragment hash changed: {path}")
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
                total += len(block)
    if total != report["originalSize"]:
        raise RuntimeError(
            f"reconstructed Wasm size is {total}, expected {report['originalSize']}"
        )
    if digest.hexdigest() != report["originalSha256"]:
        raise RuntimeError("split fragments do not reconstruct the original Wasm hash")
    stale = sorted(
        path.name
        for path in framework.iterdir()
        if re.fullmatch(re.escape(report["originalName"]) + r"\d+", path.name)
        and path.name not in expected_names
    )
    if stale:
        raise RuntimeError(f"unexpected stale split fragments remain: {stale}")
    if (framework / report["originalName"]).exists():
        raise RuntimeError("unsplit native Wasm remains beside split fragments")
    if (framework / report["missingFragmentProbe"]).exists():
        raise RuntimeError("the recorded missing-fragment probe unexpectedly exists")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("framework", type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--chunk-size", type=int, default=CHUNK_SIZE)
    args = parser.parse_args()
    framework = args.framework.resolve()
    report_path = args.report.resolve()
    if args.chunk_size <= 0:
        raise RuntimeError("chunk size must be positive")
    if not framework.is_dir():
        raise RuntimeError(f"framework directory does not exist: {framework}")

    originals = sorted(
        path
        for path in framework.glob("dotnet.native.*.wasm")
        if path.is_file() and not re.search(r"\.wasm\d+$", path.name)
    )
    if not originals:
        if not report_path.is_file():
            raise RuntimeError("native Wasm is absent and no split report exists")
        report = json.loads(report_path.read_text(encoding="utf-8"))
        verify_from_report(framework, report)
        print(
            f"{framework}: already split into {len(report['fragments'])} "
            "verified fragments"
        )
        return 0
    if len(originals) != 1:
        raise RuntimeError(
            f"expected exactly one native Wasm, found {[p.name for p in originals]}"
        )

    original = originals[0]
    stale_pattern = re.compile(re.escape(original.name) + r"\d+")
    for stale in framework.iterdir():
        if stale.is_file() and stale_pattern.fullmatch(stale.name):
            stale.unlink()

    original_digest = hashlib.sha256()
    fragments = []
    with original.open("rb") as source:
        index = 0
        while True:
            data = source.read(args.chunk_size)
            if not data:
                break
            original_digest.update(data)
            fragment = framework / f"{original.name}{index}"
            fragment.write_bytes(data)
            fragments.append(
                {
                    "name": fragment.name,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "size": len(data),
                }
            )
            index += 1
    if not fragments:
        raise RuntimeError("refusing to split an empty native Wasm file")

    report = {
        "chunkSize": args.chunk_size,
        "fragments": fragments,
        "missingFragmentProbe": f"{original.name}{len(fragments)}",
        "originalName": original.name,
        "originalSha256": original_digest.hexdigest(),
        "originalSize": original.stat().st_size,
        "splitLoaderEnabled": True,
    }
    original.unlink()
    write_report(report_path, report)
    verify_from_report(framework, report)
    for fragment in fragments:
        print(
            f"{framework / fragment['name']}: size={fragment['size']} "
            f"sha256={fragment['sha256']}"
        )
    print(
        f"Split {original.name} into {len(fragments)} fragments; "
        f"original sha256={report['originalSha256']}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, json.JSONDecodeError) as error:
        print(f"split-native-wasm: {error}", file=sys.stderr)
        raise SystemExit(1)
