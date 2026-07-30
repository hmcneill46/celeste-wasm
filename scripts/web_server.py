#!/usr/bin/env python3
"""Static loopback server with iOS-probe-equivalent MIME and isolation headers."""

from __future__ import annotations

import argparse
from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path, PurePosixPath
import threading
from urllib.error import HTTPError
from urllib.parse import unquote, urlsplit
from urllib.request import Request, urlopen
import sys

SECURITY_HEADERS = {
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Embedder-Policy": "require-corp",
    "Cross-Origin-Resource-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


class StaticHandler(BaseHTTPRequestHandler):
    server_version = "WeblesteLoopback/1"

    def __init__(self, *args, root: Path, mime: dict[str, str], **kwargs):
        self.root = root
        self.mime = mime
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:
        print(f"{self.address_string()} - {format % args}", file=sys.stderr)

    def send_security_headers(self) -> None:
        for name, value in SECURITY_HEADERS.items():
            self.send_header(name, value)

    def error(self, status: int, message: str) -> None:
        body = (message + "\n").encode()
        self.send_response(status)
        self.send_security_headers()
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_error(
        self,
        code: int,
        message: str | None = None,
        explain: str | None = None,
    ) -> None:
        del explain
        self.error(code, message or self.responses.get(code, ("Error",))[0])

    def resolved_path(self) -> Path | None:
        raw = unquote(urlsplit(self.path).path)
        candidate = PurePosixPath(raw)
        if "\0" in raw or ".." in candidate.parts:
            return None
        relative = str(candidate).lstrip("/")
        if not relative:
            relative = "index.html"
        path = (self.root / relative).resolve()
        try:
            path.relative_to(self.root)
        except ValueError:
            return None
        return path

    def content_type(self, path: Path) -> str:
        if path.name.rsplit(".", 1)[-1].startswith("wasm") and path.suffix != ".wasm":
            if path.name.endswith(tuple(str(index) for index in range(10))):
                return self.mime[".wasm-fragment"]
        return self.mime.get(path.suffix.lower(), "application/octet-stream")

    def serve(self) -> None:
        path = self.resolved_path()
        if path is None:
            self.error(403, "Forbidden")
            return
        if not path.is_file():
            self.error(404, "Not Found")
            return
        size = path.stat().st_size
        self.send_response(200)
        self.send_security_headers()
        self.send_header("Content-Type", self.content_type(path))
        self.send_header("Content-Length", str(size))
        self.end_headers()
        if self.command == "HEAD":
            return
        with path.open("rb") as source:
            while block := source.read(1024 * 1024):
                self.wfile.write(block)

    def do_GET(self) -> None:
        self.serve()

    def do_HEAD(self) -> None:
        self.serve()


def handler_for(root: Path):
    with (root / "mime-types.json").open(encoding="utf-8") as handle:
        mime = json.load(handle)
    return partial(StaticHandler, root=root, mime=mime)


def request(url: str, method: str = "GET") -> tuple[int, dict[str, str], bytes]:
    try:
        with urlopen(Request(url, method=method), timeout=10) as response:
            return response.status, dict(response.headers.items()), response.read()
    except HTTPError as error:
        return error.code, dict(error.headers.items()), error.read()


def assert_headers(headers: dict[str, str]) -> None:
    lowered = {name.lower(): value for name, value in headers.items()}
    for name, value in SECURITY_HEADERS.items():
        if lowered.get(name.lower()) != value:
            raise RuntimeError(f"missing/wrong response header: {name}")


def self_test(server: ThreadingHTTPServer, release: Path, port: int) -> None:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{port}"
        status, headers, _ = request(base + "/index.html")
        if status != 200:
            raise RuntimeError(f"index.html returned {status}")
        assert_headers(headers)
        status, headers, _ = request(base + "/_framework/dotnet.js", "HEAD")
        if status != 200 or not headers.get("Content-Type", "").startswith(
            "text/javascript"
        ):
            raise RuntimeError("dotnet.js HEAD/MIME verification failed")
        assert_headers(headers)

        manifest = json.loads(
            (release / "build-manifest.json").read_text(encoding="utf-8")
        )
        fragment = manifest["splitNativeWasm"]["fragments"][0]["name"]
        status, headers, _ = request(base + "/_framework/" + fragment, "HEAD")
        if status != 200 or headers.get("Content-Type") != "application/wasm":
            raise RuntimeError("split Wasm MIME verification failed")
        assert_headers(headers)
        missing = manifest["splitNativeWasm"]["missingFragmentProbe"]
        status, headers, _ = request(base + "/_framework/" + missing)
        if status != 404:
            raise RuntimeError(f"missing fragment returned {status}, expected 404")
        assert_headers(headers)
        status, headers, _ = request(base + "/%2e%2e/%2e%2e/etc/passwd")
        if status != 403:
            raise RuntimeError(f"traversal probe returned {status}, expected 403")
        assert_headers(headers)
        status, headers, _ = request(base + "/index.html", "POST")
        if status != 501:
            raise RuntimeError(f"unsupported method returned {status}, expected 501")
        assert_headers(headers)
        print(
            "Loopback server verification passed:\n"
            "  index.html: 200\n"
            "  dotnet.js: 200, JavaScript MIME, HEAD supported\n"
            "  split Wasm: 200, application/wasm\n"
            "  missing split fragment: 404\n"
            "  traversal attempt: 403\n"
            "  unsupported method: 501\n"
            "  COOP/COEP/CORP/nosniff: present on success and error responses\n"
            "  Browser capability probe: not run (command-line verification only)"
        )
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("release", type=Path)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=38657)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.host != "127.0.0.1":
        raise RuntimeError("this validation server may bind only to 127.0.0.1")
    release = args.release.resolve()
    if not release.is_dir():
        raise RuntimeError(f"release directory does not exist: {release}")
    server = ThreadingHTTPServer(
        (args.host, args.port), handler_for(release), bind_and_activate=True
    )
    print(f"Serving {release} at http://{args.host}:{args.port}/")
    if args.verify:
        self_test(server, release, args.port)
    else:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nStopping.")
        finally:
            server.server_close()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, KeyError, json.JSONDecodeError) as error:
        print(f"web-server: {error}", file=sys.stderr)
        raise SystemExit(1)
