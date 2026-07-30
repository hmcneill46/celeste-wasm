#!/usr/bin/env python3
"""Apply exact-count, auditable patches to generated .NET WebAssembly files."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_report(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def one_generated_file(directory: Path, pattern: str) -> Path:
    matches = sorted(
        path
        for path in directory.glob(pattern)
        if path.is_file() and not re.search(r"\.wasm\d+$", path.name)
    )
    if len(matches) != 1:
        raise RuntimeError(
            f"expected exactly one {pattern} in {directory}, found "
            f"{len(matches)}: {[path.name for path in matches]}"
        )
    return matches[0]


def patch_text(
    path: Path,
    name: str,
    old_pattern: str,
    replacement: str,
    expected_count: int,
) -> dict:
    text = path.read_text(encoding="utf-8")
    new_count = text.count(replacement)
    old_matches = list(re.finditer(old_pattern, text))
    old_count = len(old_matches)

    if old_count == expected_count and new_count == 0:
        updated, replaced = re.subn(old_pattern, lambda _: replacement, text)
        if replaced != expected_count:
            raise RuntimeError(f"{name}: internal replacement count changed")
        path.write_text(updated, encoding="utf-8")
        status = "patched"
    elif old_count == 0 and new_count == expected_count:
        status = "already-patched"
    else:
        raise RuntimeError(
            f"{name}: expected either {expected_count} unpatched and 0 patched "
            f"matches, or 0 unpatched and {expected_count} patched matches; "
            f"found old={old_count}, patched={new_count} in {path}"
        )

    verified = path.read_text(encoding="utf-8")
    verified_old = len(list(re.finditer(old_pattern, verified)))
    verified_new = verified.count(replacement)
    if verified_old != 0 or verified_new != expected_count:
        raise RuntimeError(
            f"{name}: post-patch verification failed "
            f"(old={verified_old}, patched={verified_new})"
        )
    print(f"{path}: {name}: {status}, replacements={expected_count}")
    return {
        "file": path.name,
        "name": name,
        "replacementCount": expected_count,
        "status": status,
    }


def patch_framework(args: argparse.Namespace) -> int:
    framework = args.framework.resolve()
    if not framework.is_dir():
        raise RuntimeError(f"framework directory does not exist: {framework}")
    native = one_generated_file(framework, "dotnet.native.*.js")
    runtime = one_generated_file(framework, "dotnet.runtime.*.js")
    reports = []

    reports.append(
        patch_text(
            native,
            "canvas-transfer",
            r"var offscreenCanvases ?= ?\{\};"
            r"(?!if\(globalThis\.window&&"
            r"!window\.TRANSFERRED_CANVAS\))",
            'var offscreenCanvases={};if(globalThis.window&&'
            '!window.TRANSFERRED_CANVAS){transferredCanvasNames=[".canvas"];'
            "window.TRANSFERRED_CANVAS=true;}",
            1,
        )
    )
    reports.append(
        patch_text(
            runtime,
            "uleb-limit",
            re.escape("this.appendULeb(32768)"),
            "this.appendULeb(65535)",
            1,
        )
    )
    reports.append(
        patch_text(
            native,
            "fmod-main-thread-proxy",
            re.escape("return runEmAsmFunction(code,sigPtr,argbuf)"),
            "return runMainThreadEmAsm(code,sigPtr,argbuf,1)",
            1,
        )
    )
    payload = {
        "kind": "generated-runtime",
        "patches": reports,
        "postPatchFiles": {
            native.name: file_hash(native),
            runtime.name: file_hash(runtime),
        },
    }
    write_report(args.report.resolve(), payload)
    return 0


def patch_pinvoke(args: argparse.Namespace) -> int:
    path = args.file.resolve()
    if not path.is_file():
        raise RuntimeError(f"generated P/Invoke table does not exist: {path}")
    report_path = args.report.resolve()
    before = path.read_text(encoding="utf-8")
    expectations = {
        "Celeste_Wasm_mm": args.expected_identifier,
        "Celeste.Wasm.mm": args.expected_assembly,
    }
    counts = {old: before.count(old) for old in expectations}

    if counts == expectations:
        before_hash = file_hash(path)
        after = before
        for old in expectations:
            after = after.replace(old, "Celeste")
        path.write_text(after, encoding="utf-8")
        status = "patched"
    elif all(count == 0 for count in counts.values()) and report_path.is_file():
        existing = json.loads(report_path.read_text(encoding="utf-8"))
        if existing.get("postPatchSha256") != file_hash(path):
            raise RuntimeError(
                "P/Invoke names are absent but the current file does not match "
                "the prior patch report"
            )
        existing["file"] = path.name
        write_report(report_path, existing)
        print(f"{path}: pinvoke-table: already-patched")
        return 0
    else:
        raise RuntimeError(
            "P/Invoke pattern count mismatch in "
            f"{path}: expected {expectations}, found {counts}"
        )

    remaining = {old: path.read_text(encoding="utf-8").count(old) for old in counts}
    if any(remaining.values()):
        raise RuntimeError(f"P/Invoke post-patch verification failed: {remaining}")
    payload = {
        # Reports are copied into the release manifest. Keep them independent
        # of the checkout location and avoid leaking a developer host path.
        "file": path.name,
        "kind": "pinvoke-table",
        "originalSha256": before_hash,
        "patches": [
            {"from": old, "replacement": "Celeste", "replacementCount": count}
            for old, count in expectations.items()
        ],
        "postPatchSha256": file_hash(path),
        "status": status,
    }
    write_report(report_path, payload)
    print(
        f"{path}: pinvoke-table: patched, "
        f"replacements={sum(expectations.values())}"
    )
    return 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)

    framework = subparsers.add_parser("framework")
    framework.add_argument("framework", type=Path)
    framework.add_argument("--report", required=True, type=Path)
    framework.set_defaults(func=patch_framework)

    pinvoke = subparsers.add_parser("pinvoke")
    pinvoke.add_argument("file", type=Path)
    pinvoke.add_argument("--report", required=True, type=Path)
    pinvoke.add_argument("--expected-identifier", type=int, required=True)
    pinvoke.add_argument("--expected-assembly", type=int, required=True)
    pinvoke.set_defaults(func=patch_pinvoke)
    return parser.parse_args()


if __name__ == "__main__":
    try:
        options = parse_args()
        raise SystemExit(options.func(options))
    except (OSError, RuntimeError, UnicodeError, json.JSONDecodeError) as error:
        print(f"patch-generated-runtime: {error}", file=sys.stderr)
        raise SystemExit(1)
