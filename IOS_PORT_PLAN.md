# Webleste iOS repository audit and port plan

Audit date: 2026-07-30

Repository: `MercuryWorkshop/celeste-wasm`

Audited branch: `threads-v2`

Audited commit: `70ab8ae` (`fix pnpm`)

This document is an audit and implementation plan, not a claim that Webleste
currently runs on iOS. No iOS application has been implemented or tested as
part of this audit.

## 1. Current Webleste architecture

### 1.1 High-level data and execution flow

Webleste is a web application around a custom, multithreaded .NET WebAssembly
runtime:

1. Vite builds the TypeScript/Dreamland frontend.
2. `loader/CelesteLoader.csproj` publishes a .NET WebAssembly application.
3. The .NET application statically links custom WebAssembly builds of SDL 3,
   FNA3D, FAudio, MojoShader, FMOD, Lua, MonoMod support, and crypto support.
4. The release build copies the generated `.NET` `_framework` directory into
   `frontend/public`, mutates generated JavaScript, and splits the main native
   WASM file into 20 MiB pieces.
5. At runtime the frontend starts a .NET pthread pool, mounts the origin-private
   file system (OPFS) at `/libsdl`, mounts published managed assemblies through
   an Emscripten fetch-backed filesystem, and calls the exported C# bootstrap
   methods.
6. A user supplies an FNA Celeste installation. The browser copies `Content/`
   and `Celeste.exe` into OPFS.
7. `loader/Patcher.cs` uses MonoMod in the browser to create
   `/libsdl/CustomCeleste.dll`. Vanilla mode applies only the WebAssembly
   patches; optional Everest mode first installs the Everest patch set.
8. `loader/Celeste.cs` loads the patched assembly, points Celeste/FNA at the
   virtual filesystem, creates the game, runs a few transition frames, and then
   enters the game loop.
9. Rendering is performed through SDL 3/FNA on a .NET worker. The HTML canvas is
   transferred for worker rendering using `OffscreenCanvas` plus a generated
   Emscripten JavaScript patch.
10. Audio uses the linked FMOD WebAssembly libraries and Web Audio. Generated
    Emscripten glue is patched so an FMOD `EM_ASM` call is proxied to the main
    browser thread.

No Celeste executable or `Content/` tree is present in this repository. The
proprietary input is expected to be supplied and patched after deployment.

### 1.2 Runtime components

| Component | Current role |
| --- | --- |
| `frontend/` | Vite/Dreamland UI, setup flow, OPFS explorer, game launcher, Steam/Everest features |
| `loader/` | .NET WASM entry point, filesystem mounting, Celeste loading, browser interop, native static libraries |
| `patcher/` | MonoMod patch module applied to the user's Celeste assembly |
| `corefier/` | Converts .NET Framework assembly details for the modern runtime |
| `Steamworks/` | Steam API shims and currently disabled UI paths for Steam downloads/cloud |
| `FNA` | Cloned dependency; FNA game framework |
| `MonoMod` | Cloned and commit-pinned runtime patching dependency |
| `NLua` | Cloned dependency with `nlua.patch` applied |
| `SteamKit2.WASM` | Cloned dependency used by Steam support |
| `statics/` | Downloaded custom WebAssembly archives, custom .NET runtime pack, and Emscripten SDK |

`FNA`, `MonoMod`, `NLua`, `SteamKit2.WASM`, `statics/`, generated .NET output,
`frontend/public/_framework`, and `frontend/dist` are all ignored build
artifacts or dependencies, not part of a fresh clone.

### 1.3 Storage and import flow

`frontend/src/fs.tsx` evaluates
`await navigator.storage.getDirectory()` at module load and exports that OPFS
root. The setup screen:

- checks for the expected `Content` subdirectories and `.ContentExists`;
- accepts a directory with `Content/` plus `Celeste.exe` (or an Everest
  installation with `orig/Celeste.exe`);
- uses `showDirectoryPicker()` when available;
- has a drag/drop fallback using the File and Directory Entries API;
- has a separate `<input type="file">` path for importing a Webleste-exported
  `.tar` or `.tar.gz`;
- stores the patched assembly as `CustomCeleste.dll`;
- provides a browser-based OPFS explorer and archive import/export tools.

The archive setup route is not currently a raw Celeste installer. It extracts
an already prepared Webleste root and proceeds directly to startup. An iOS raw
Celeste archive importer must therefore be a new, explicit path and must end by
running `PatchCeleste(false)`.

### 1.4 Documentation/implementation inconsistencies and audit findings

1. **The current projects target .NET 10, not .NET 9.**
   `loader/CelesteLoader.csproj`, `patcher/Celeste.Wasm.mm.csproj`,
   `corefier/NETCoreifier.csproj`, and `Steamworks/Steamworks.NET.csproj` target
   `net10.0`. The Makefile also copies from
   `loader/bin/Release/net10.0/publish/wwwroot/_framework`.

2. **The README and frontend were stale at audit time.**
   Stage 0 corrects both to .NET 10 and documents the repository-local
   bootstrap/release commands.

3. **GitHub Actions was stale at audit time.**
   Stage 0 replaces its moving pnpm and .NET 9/8 setup with the same pinned
   bootstrap, clean build, validation, and server verification used locally.

4. **The missing runtime-pack root cause is confirmed.**
   The .NET 10 migration removed the explicit restore with repository-local
   `NUGET_PACKAGES` that the earlier build performed, but retained the
   `replaceruntime.sh` hook. Stage 0 restores workload set `10.0.103` and all
   packages into `.tools/nuget/packages` before transactionally replacing and
   verifying the exact `10.0.3` multithreaded browser-WASM pack.

5. **The audited Makefile was Linux/GNU-oriented.**
   Stage 0 moves mutation and splitting into checked Python tools and reduces
   the Makefile to portable wrappers. The frozen statics archive contains Linux
   x86-64 host tools; on Apple Silicon the build retains its custom Emscripten
   sources/cache while selecting the matching official .NET `10.0.3`
   osx-arm64 LLVM/Binaryen/Node host packs. A digest-pinned Linux amd64
   container remains available as a fallback.

6. **Several patch/build-helper files are no longer active.**
   `emsdk.patch`, `emsdk.2.patch`, `lua.patch`, `sanitizeemsdk.py`, and
   `hackfix.sh` are present but are not called by the current Makefile or
   project. The custom `statics/emsdk.zip` may already incorporate relevant
   fixes, but that provenance needs verification. `nlua.patch` is still applied.

7. **Dependency reproducibility was mixed at audit time.**
   `build/dependencies.lock` now records all nine statics hashes/sizes, the
   exact FNA/MonoMod/NLua/SteamKit2.WASM commits, and the Node, pnpm, SDK,
   workload, runtime-pack, and container versions.

8. **The checked-in `_headers` file is deployment metadata, not runtime
   enforcement.** It contains COOP and COEP rules for hosts such as Cloudflare
   Pages. `WKWebView.loadFileURL` will not interpret it. An iOS server must emit
   real HTTP headers.

9. **The checked-in `_headers` file does not set CORP.** Same-origin resources
   do not normally need explicit CORP under `COEP: require-corp`, but the
   proposed iOS server should set `Cross-Origin-Resource-Policy: same-origin`
   consistently as an additional invariant.

10. **The stated memory requirement is inconsistent.** The README says about
    600 MiB; the setup UI says about 1 GiB. The link allows growth to
    4 GiB minus one 64 KiB WASM page. Real peak resident memory in an iOS
    WebContent process is unknown and is a major physical-device risk.

11. **Steam download code exists even though its setup button is commented
    out.** The iOS flavor must explicitly remove or disable all proprietary-game
    download paths. Legal local import is the only permitted input path.

## 2. Exact current web build and release output

### 2.1 Entry points

```sh
./scripts/bootstrap-web-toolchain.sh
./scripts/fetch-web-dependencies.sh
./scripts/build-web.sh --clean
./scripts/validate-web-build.sh artifacts/webleste-web
./scripts/serve-web-build.sh --verify artifacts/webleste-web
```

`--incremental` is an explicit faster mode that reuses generated state only
after inputs are revalidated. On a host unable to run the frozen Linux tools,
`scripts/build-web-container.sh --clean` uses the digest-pinned Linux amd64
fallback with Docker Engine, Colima, Podman, or nerdctl.

### 2.2 Exact clean release process

1. `scripts/web-env.sh` selects repository-local Node `22.23.2`, pnpm `11.9.0`,
   .NET SDK/workload set `10.0.103`, NuGet paths, stores, locale, and telemetry
   settings.
2. `fetch-web-dependencies.sh` verifies all statics assets from release
   `5ca6e290-3dbe-49dd-b7f8-647e3af0a709`, checks out every source dependency at
   its locked commit recursively, and verifies/applies `nlua.patch`.
3. The checked patch-script fixture suite runs.
4. The `wasm-tools` workload is restored at workload version `10.0.103`. On
   Apple Silicon, matching `10.0.3` osx-arm64 host executables drive the
   custom frozen Emscripten sources and cache; a compile/link probe must pass.
5. `dotnet restore` populates `.tools/nuget/packages`, including
   `microsoft.netcore.app.runtime.mono.multithread.browser-wasm/10.0.3`.
6. `replaceruntime.sh --prepare` verifies the statics archive layout/hash,
   backs up the stock pack, stages a complete replacement, swaps it
   transactionally, and then verifies every archived file. The project invokes
   `--verify` again before build, so stock fallback is impossible.
7. `dotnet publish loader/CelesteLoader.csproj -c Release --no-restore` runs
   AOT with threads, SIMD, Wasm exception handling, WasmFS, OffscreenCanvas,
   WebGL 2, FMOD/FNA natives, and the checked P/Invoke mutation. Required
   MSBuild markers are verified in the build log.
8. `_framework` is copied to `frontend/public/`. The canvas transfer, ULEB
   limit, and FMOD proxy mutations each require their exact old/new match
   counts; changed generated code fails the build.
9. The native Wasm is split into deterministic 20 MiB numbered fragments,
   stale fragments are removed, reconstruction is hash-checked, and the
   unsplit file is removed.
10. `pnpm install --frozen-lockfile` and `pnpm build` produce `frontend/dist/`.
11. The site and MIME map are staged, `build-manifest.json` is generated, and
    the full structure/reference/runtime-patch/proprietary-content validation
    runs before and after atomic publication.

### 2.3 Expected release output

Vite's intermediate output remains:

```text
frontend/dist/
```

The validated release consumed by the future iOS bundle is:

```text
artifacts/webleste-web/
```

GitHub Actions uploads the validated artifact directory and packages the same
contents for the continuous release/deployment jobs.

Expected contents include:

- `index.html`;
- Vite-hashed JavaScript and CSS in `assets/`;
- copied public images, fonts, `robots.txt`, and `_headers`;
- `_framework/dotnet.js`, boot configuration, managed assemblies, worker/glue
  scripts, and other .NET runtime resources;
- split native WASM fragments named like the original
  `dotnet.native.<hash>.wasm0`, `.wasm1`, and so on;
- `build-manifest.json` and `mime-types.json`;
- the bundled Epoxy WASM asset emitted by Vite.

There is no generated output in a fresh clone, and all toolchains, dependency
checkouts, NuGet state, and artifacts are ignored.

### 2.4 Script and patch-helper inventory

| File | Current status and purpose |
| --- | --- |
| `Makefile` | Portable convenience wrappers around the checked scripts; it contains no generated-file mutations. |
| `package.json` | Active frontend scripts: TypeScript+Vite build, Vite dev/preview, and Prettier. |
| `replaceruntime.sh` | Explicitly prepares or verifies the repository-local `10.0.3` multithread runtime pack transactionally; MSBuild runs verification only. |
| `scripts/patch-generated-runtime.py` | Exact-count generated JavaScript and P/Invoke mutations with JSON evidence. |
| `scripts/split-native-wasm.py` | Deterministic 20 MiB splitting, stale cleanup, fragment hashes, and reconstruction verification. |
| `scripts/build-web.sh` | Clean/incremental release orchestration, manifest generation, and validation. |
| `scripts/validate-web-build.sh` | Structure, reference, content, runtime patch, split, MIME, and manifest audit. |
| `scripts/serve-web-build.sh` | Loopback-only server with isolation headers, explicit MIME types, streaming, HEAD, real 404s, and command-line self-test. |
| `nlua.patch` | Active; applied immediately after cloning NLua. It makes callback annotations unconditional and supplies a local `MonoPInvokeCallbackAttribute`, among other WASM callback changes. |
| `hackfix.sh` | Inactive and stale-looking; empties two generated .NET 9 `iced` assembly-attribute files under MonoMod build output. |
| `sanitizeemsdk.py` | Inactive in the current Makefile; copied from the .NET runtime tooling to update/prune npm content and remove tests/large unused Emscripten components. It is mutating build-preparation tooling, not a host diagnostic. |
| `emsdk.patch` | Inactive in the current Makefile; changes an Emscripten HTML5 callback proxy from synchronous stack-backed dispatch to asynchronous heap-backed dispatch. |
| `emsdk.2.patch` | Inactive in the current Makefile; fixes a WasmFS `ProxyWorker` construction race while retaining its proxy-queue heartbeat. |
| `lua.patch` | Inactive in the current Makefile; configures Lua for Emscripten/pthreads and changes the `lua_setmetatable` signature. The repository already contains `loader/lua54.a`. |
| `.github/workflows/main.yml` | Runs the pinned bootstrap, clean validated build, and loopback server self-test on Ubuntu, then publishes the validated artifact. |
| `frontend/public/_headers` | Copied into release output for compatible static hosts; it is not executed locally and does not configure `WKWebView` by itself. |

## 3. Features essential for startup

“Essential” below means required by the current code before or during vanilla
startup, not merely used by optional Everest/Steam features.

| Feature | Evidence and startup importance |
| --- | --- |
| Standard HTTP-style origin | Dynamic modules, workers, fetch-backed WasmFS, stable storage identity, correct MIME, and COOP/COEP are all simplest and most predictable over HTTP(S). |
| Cross-origin isolation | The .NET loader enables WASM threads and creates a pthread pool. `SharedArrayBuffer` and WASM shared memory require `crossOriginIsolated === true`, normally from COOP+COEP. |
| WebAssembly threads and Atomics | `WasmEnableThreads` is true and the frontend requests an initial pthread pool of 16. There is no current single-thread fallback. |
| Web Workers | Required implicitly by .NET/Emscripten pthreads and explicitly by `xxh64.worker.ts` during hashing/patching. |
| WebAssembly SIMD and exception handling | Enabled in `CelesteLoader.csproj`; the shipped binary may fail validation if WebKit lacks the compiled features. |
| Large WASM memory | The link permits nearly 4 GiB. Reported practical use is roughly 600 MiB to 1 GiB before WebKit/process overhead. |
| `OffscreenCanvas` transferred to a worker | Required because rendering occurs on the .NET deputy/worker thread. The generated glue is patched specifically for this transfer. |
| Worker-side WebGL 2 | The link sets `MIN_WEBGL_VERSION=2`; FNA3D renders through SDL 3's OpenGL/WebGL path from the transferred canvas. |
| OPFS | `navigator.storage.getDirectory()` runs at frontend module evaluation. WasmFS then mounts its OPFS backend at `/libsdl`; content, patched binaries, settings, and saves live there. |
| File System API OPFS handles | The frontend enumerates directories, creates writable streams, reads files, and removes entries. WasmFS may use synchronous OPFS access from workers. |
| Fetch, `Response`, and readable streams | Used by the .NET resource loader to concatenate split WASM pieces and by the fetch-backed assembly filesystem. |
| Correct MIME types | JavaScript modules/workers need JavaScript MIME; the reconstructed runtime response is explicitly `application/wasm`; fonts/images also need sensible types, especially with `nosniff`. |
| Cache Storage | `frontend/src/epoxy.ts` opens `window.caches` at module evaluation. Even vanilla startup can fail before showing UI if Cache Storage is unavailable. |
| Web Audio / `AudioContext` | FMOD uses Web Audio. The frontend wraps every `AudioContext` and suspends/resumes contexts with page visibility. Audio activation must succeed from the Play gesture. |
| Gamepad API through SDL 3 | No repository JavaScript handles controllers directly. Initial controller support depends on SDL 3's Emscripten backend seeing WebKit's Gamepad API. |
| ES modules, dynamic import, top-level await, ES2022 | Used throughout the frontend and to dynamically import `_framework/dotnet.js`. |
| Blob URLs and compression streams | Used by file/archive utilities. Gzip archive import uses `DecompressionStream`; raw `.tar` can avoid making gzip support a startup gate. |

The File System Access picker methods (`showDirectoryPicker`,
`showOpenFilePicker`, and `showSaveFilePicker`) are not essential if the iOS
shell supplies a native importer. They are not available in Safari in the same
form as Chromium, so they must not be the primary iOS import UI.

Keyboard Lock and browser fullscreen are attempted by the existing UI but are
nonessential and already guarded by exception handling. Steam, WebSocket proxy,
Everest download, mod browsing, analytics, and cloud features are not required
for first vanilla startup and should be excluded or disabled in the initial iOS
flavor.

## 4. Likely WebKit compatibility risks

WebKit documents that:

- COOP+COEP enable `SharedArrayBuffer` and WASM threading from Safari/iOS 15.2:
  <https://webkit.org/blog/12140/new-webkit-features-in-safari-15-2/>
- OPFS is available from iOS 15.2, including synchronous access handles in
  workers:
  <https://webkit.org/blog/12257/the-file-system-access-api-with-origin-private-file-system/>
- Safari/iOS 17 adds WebGL support in `OffscreenCanvas`:
  <https://webkit.org/blog/14445/webkit-features-in-safari-17-0/>

Those are encouraging prerequisites, not proof of this application. Risks are:

1. **Loopback `WKWebView` cross-origin isolation.** It must be verified that a
   top-level `http://127.0.0.1:38657/` document in the embedded view processes
   COOP/COEP and exposes shared memory exactly as Safari does.
2. **The combined threaded render path.** A tiny OffscreenCanvas demo is not the
   same as .NET-created pthread workers, Emscripten's manual canvas-transfer
   patch, SDL 3, FNA3D, and WebGL 2 operating together.
3. **Memory/jetsam.** A WebContent process using 600 MiB–1 GiB or more may be
   killed even on an iPhone 15 Pro Max. WASM memory, JIT/AOT code, GPU resources,
   OPFS buffers, and native shell memory all count differently.
4. **WasmFS OPFS concurrency.** The repository carries an old WasmFS thread
   race patch but no longer applies it directly. The downloaded Emscripten SDK
   must be checked to see whether the fix is included. Deadlock behavior must
   be tested under real WebKit workers.
5. **Generated-glue patch fragility.** All three `sed` substitutions rely on
   exact private/generated .NET/Emscripten text. A build can succeed while a
   substitution matches zero times unless the build adds match-count checks.
6. **Split WASM loader behavior.** Every fragment needs 200 status, streaming
   response bodies, the right ordering, and a terminating 404. The server must
   not rewrite missing fragments to `index.html`.
7. **Audio thread and autoplay behavior.** FMOD depends on the main-thread
   `EM_ASM` rewrite and Web Audio activation/resume behavior. iOS interruptions,
   Bluetooth audio route changes, and backgrounding are untested.
8. **Controller exposure and mapping.** WebKit has Gamepad API support in
   `WKWebView`, but SDL 3 mapping, connection timing, button labels, analog
   ranges, pause/menu behavior, and reconnects need physical testing.
9. **OPFS durability and quota.** The exact origin and persistent
   `WKWebsiteDataStore` must remain stable. iOS can evict origin data under
   storage pressure unless persistence is granted; app deletion will remove it.
10. **Cache Storage.** A top-level Cache API open is currently unconditional.
    It should be probed and made nonfatal for vanilla offline startup if WebKit
    behaves differently in the embedded view.
11. **iOS lifecycle.** Suspending the app can pause workers, audio, the server,
    and WebGL. WebContent process termination must be detected and recovered
    without corrupting OPFS.
12. **ATS and loopback HTTP.** Apple documents changed IP-address handling in
    iOS 17. Use the narrow `NSAllowsLocalNetworking` declaration rather than a
    global arbitrary-load exception, then verify on-device:
    <https://developer.apple.com/documentation/bundleresources/information-property-list/nsapptransportsecurity/nsallowslocalnetworking>
13. **File picker mismatch.** Chromium-style directory pickers are unavailable.
    Drag/drop is not a practical iPhone setup path. A native document picker and
    import bridge are required.
14. **Web validation is necessary but not an iOS runtime test.** Stage 0
    addresses the audited .NET mismatch, stale CI, missing runtime-pack restore,
    moving dependencies, and GNU-only mutations, and produces a validated
    release. The remaining gate is the physical-device WebKit probe below; the
    command-line checks do not prove that the game starts in `WKWebView`.

## 5. Proposed iOS architecture

### 5.1 Native shell

- A small SwiftUI application, using a `UIViewRepresentable` wrapper where
  direct `WKWebView` control is needed.
- Display name: `Webleste iOS`.
- Bundle identifier: `com.harrymcneill.webleste`.
- Deployment target: iOS 17.0.
- Supported orientations: landscape left and landscape right only.
- One persistent `WKWebView` configured with
  `WKWebsiteDataStore.default()`, not an ephemeral data store.
- A navigation policy that keeps the game at the loopback origin, sends
  user-initiated external documentation links to the system browser, and blocks
  unexpected in-view navigation.
- No analytics tag and no remote proprietary-content download path in the iOS
  frontend flavor.

### 5.2 Bundled web site and loopback server

- Build Webleste separately and copy the exact validated
  `artifacts/webleste-web/` release into an application resource directory
  such as `Resources/WebBuild`.
- Start a minimal HTTP/1.1 static server before creating/loading the web view.
- Bind only to IPv4 `127.0.0.1`, fixed port `38657`.
- Load exactly `http://127.0.0.1:38657/`; never alternate between
  `localhost` and `127.0.0.1`.
- If the fixed port cannot be bound, show a diagnostic error and retry. Do not
  silently choose a random port because that creates a new OPFS origin.
- Serve only `GET` and `HEAD`, reject traversal/encoded traversal, do not expose
  directory listings, and stream large assets rather than buffering them.
- Return real 404s for missing split-WASM fragments.
- Supply correct MIME types, especially:
  - `.html`: `text/html; charset=utf-8`
  - `.js`/`.mjs`: `text/javascript; charset=utf-8`
  - `.css`: `text/css; charset=utf-8`
  - `.wasm` and `.wasm0`-style fragments: `application/wasm` or
    `application/octet-stream` for fragments (the reconstructed response is
    `application/wasm`)
  - `.json`: `application/json`
  - `.dll`/`.dat`: `application/octet-stream`
  - fonts and images by their standard MIME types.
- Add these headers to successful resources and error responses:

  ```text
  Cross-Origin-Opener-Policy: same-origin
  Cross-Origin-Embedder-Policy: require-corp
  Cross-Origin-Resource-Policy: same-origin
  X-Content-Type-Options: nosniff
  ```

- Use cache policy by asset role: revalidate `index.html` and boot manifests;
  immutable caching is safe for content-hashed assets. The application-bundled
  site itself remains available in Airplane Mode.
- Declare `NSAllowsLocalNetworking = YES`; do not use the broader
  `NSAllowsArbitraryLoads` unless a physical test proves the narrow setting
  insufficient and the exception can be justified.

### 5.3 Native/web boundary

Use a small, versioned `WKScriptMessageHandler` bridge only for shell concerns:

- readiness and feature-probe results;
- presenting the native file importer;
- reporting import progress/errors;
- app lifecycle notifications if the web runtime needs them;
- exporting a user-created backup archive.

Large Celeste archives must not be base64-encoded through
`evaluateJavaScript`. The native importer should stage the selected file inside
the app container, and the loopback server should expose it through a
short-lived, unguessable, same-origin import URL. JavaScript can stream that URL
into OPFS, validate it, delete the staged copy, then invoke vanilla patching.

### 5.4 Security and content policy

- No `Celeste.exe`, `CustomCeleste.dll`, `Content/`, FMOD banks from the game,
  or other user game files in the source tree, WebBuild resource, app bundle, or
  IPA.
- No code path in the iOS flavor that downloads Celeste depots or game content.
- Imported files remain on-device in app staging/OPFS and are never sent to a
  remote service.
- The local server is not reachable on Wi-Fi/cellular interfaces.
- The local server maps a fixed allowlisted root and a short-lived import token;
  it is not a general file server.

## 6. Delivery decision matrix

Ratings are relative to this application, where multithreaded WASM, worker
WebGL, OPFS, and offline operation are more important than minimum native code.

| Option | Offline bundle | Standard origin and headers | Stable OPFS origin | Main risks | Decision |
| --- | --- | --- | --- | --- | --- |
| `WKWebView.loadFileURL` | Excellent | Poor. `file:` cannot provide real HTTP COOP/COEP response semantics and has module/worker/fetch edge cases. | Unclear/fragile because file origins and read-access URLs are special. | No reliable cross-origin isolation; opaque/local origin behavior; generated framework fetches. | Reject for threaded build. |
| `WKURLSchemeHandler` | Excellent | Mixed. It can return URL responses and WebKit treats registered schemes as potentially trustworthy, but COOP/COEP, worker loading, streaming, and shared-memory behavior on a custom scheme are insufficiently proven. | Potentially stable if scheme/host never changes. | Custom-scheme WebKit special cases; MIME/stream cancellation implementation; uncertain `crossOriginIsolated`. | Keep as a small experiment, not primary. |
| Loopback HTTP server | Excellent | Best local option. Normal HTTP fetch, worker, MIME, status, and response-header behavior. | Good if the exact `http://127.0.0.1:38657` origin and persistent data store never change. | ATS/local-network behavior, port collision, server lifecycle, and whether embedded WebKit honors COOP/COEP on loopback. | **Primary architecture.** |
| Remotely hosted HTTPS build | Requires network/cache | Excellent and closest to the existing deployed site. | Good with a permanent HTTPS origin. | Network dependency, deployment availability/version drift, larger supply-chain surface, and loss of fully bundled/offline startup. | Fallback for loopback isolation failure. |

## 7. Chosen primary architecture

Choose the native SwiftUI/Swift shell, persistent `WKWebView`, bundled
`artifacts/webleste-web`, and loopback HTTP server at
`http://127.0.0.1:38657`.

It preserves the existing web runtime, provides standard response semantics for
COOP/COEP/CORP, works offline, allows correct worker/module/MIME behavior, and
gives OPFS a deterministic origin. It also leaves legal game files outside the
IPA and lets a native document picker handle iOS file import.

This choice is provisional. Stage 1 must prove on a physical iPhone 15 Pro Max
that the loopback document is cross-origin isolated and can combine shared WASM
memory, .NET workers, worker WebGL 2, OPFS, Web Audio, and a controller. If that
probe fails, implementing the rest of the shell would not make the existing
game runtime viable.

## 8. Fallback if loopback cross-origin isolation fails

The first fallback is the same native shell and persistent `WKWebView`, loading
a fixed, project-controlled HTTPS origin that hosts the exact versioned Webleste
build with COOP, COEP, and CORP. The app must:

- pin one permanent origin, not per-release subdomains;
- verify a bundled build identifier after load so native/web versions cannot
  silently diverge;
- keep all imported game files in that origin's on-device OPFS;
- never upload or remotely fetch proprietary Celeste content;
- present a clear network requirement and fail closed if the expected build
  cannot be verified.

This fallback addresses a loopback-specific header/origin limitation. If a
remote HTTPS page in `WKWebView` also cannot expose the required shared-memory
and worker-rendering features, there is no small wrapper-level fallback. The
choices would then be:

1. a major rearchitecture to a non-threaded/main-thread WASM build with a
   different renderer/filesystem strategy; or
2. use Safari/PWA delivery instead of a self-contained iOS wrapper.

Neither is in scope until the physical feature probe demonstrates the need.

## 9. Stable origin and durable OPFS

OPFS is origin-scoped. Stability requires all of the following:

- always use the exact scheme/host/port tuple
  `http://127.0.0.1:38657`;
- do not switch to `localhost`, another port, `file:`, a custom scheme, or HTTPS
  in a later release without an explicit data migration/export plan;
- use `WKWebsiteDataStore.default()` and the same app bundle identifier;
- never clear WebKit website data during normal updates or troubleshooting;
- serve new app versions at the same URL paths/origin;
- call and record `navigator.storage.persist()`/`persisted()` where supported,
  while treating a refused persistence request as a risk rather than success;
- provide a user-visible export/backup function because uninstalling the app
  removes its container and storage pressure may still cause eviction.

Acceptance must write a unique OPFS marker and test save, terminate the app,
reboot the phone, relaunch, and verify byte-for-byte persistence. An app upgrade
test must repeat the check.

Changing to the remote HTTPS fallback changes the origin and cannot see data
created under loopback. The fallback decision must therefore happen before the
user imports a large game installation, or the loopback build must offer an
export first.

## 10. Importing legally owned Celeste files

The primary user workflow is:

1. On the user's Mac, locate the legally owned FNA Celeste resources. For Steam
   on macOS this is commonly:

   ```text
   ~/Library/Application Support/Steam/steamapps/common/Celeste/Celeste.app/Contents/Resources
   ```

2. Create an unmodified archive containing only the required `Celeste.exe` and
   `Content/` tree. `.tar` is the first format to support; `.tar.gz` can follow
   after `DecompressionStream` is proven.
3. Transfer the archive to Files using AirDrop, iCloud Drive, Finder, or another
   user-controlled method.
4. In Webleste iOS, choose “Import legally owned FNA files.” A native
   `UIDocumentPickerViewController`/SwiftUI file importer obtains a
   security-scoped URL and stages the file.
5. Validate before extraction:
   - archive paths are relative, normalized, and cannot escape the destination;
   - reject symlinks/hardlinks/device entries for the initial implementation;
   - require `Celeste.exe`;
   - require `Content/Dialog`, `Effects`, `FMOD`, `Graphics`, `Maps`, `Monocle`,
     `Overworld`, and `Tutorials`;
   - enforce explicit size/file-count limits and available-space checks;
   - never overwrite an existing installation without a user-confirmed,
     recoverable replacement flow.
6. Stream the archive over a one-time same-origin loopback URL into OPFS.
7. Create `.ContentExists`, run `PatchCeleste(false)`, and verify that
   `CustomCeleste.dll` was created.
8. Delete the staged archive. Retain only the user's on-device OPFS copy and
   derived patched file.

The current Steam depot downloader and Everest downloader are not part of the
initial iOS build. Vanilla local import must work first.

## 11. Producing unsigned and development-signed IPA files

The eventual Xcode project should expose one Release scheme and copy a verified
web build into the app resources during a deterministic build step. Example
paths below are illustrative until the project exists.

### 11.1 Unsigned IPA

Build a device `.app` without signing:

```sh
xcodebuild \
  -project ios/WeblesteIOS.xcodeproj \
  -scheme WeblesteIOS \
  -configuration Release \
  -sdk iphoneos \
  -destination 'generic/platform=iOS' \
  -derivedDataPath build/DerivedData \
  CODE_SIGNING_ALLOWED=NO \
  build
```

Copy the resulting `Release-iphoneos/*.app` into a directory named `Payload/`
and ZIP `Payload/` as `Webleste-iOS-unsigned.ipa` using `ditto`. The unsigned IPA
is an artifact for a sideloading signer; iOS will not launch it until it is
properly signed and provisioned.

The packaging script must fail if there is not exactly one expected `.app` or
if an audit finds prohibited Celeste content in the bundle.

### 11.2 Development-signed IPA

With an Apple Development certificate, registered device, selected team, and
automatic or explicit development provisioning:

```sh
xcodebuild \
  -project ios/WeblesteIOS.xcodeproj \
  -scheme WeblesteIOS \
  -configuration Release \
  -destination 'generic/platform=iOS' \
  -archivePath build/WeblesteIOS.xcarchive \
  DEVELOPMENT_TEAM=TEAM_ID \
  PRODUCT_BUNDLE_IDENTIFIER=com.harrymcneill.webleste \
  -allowProvisioningUpdates \
  archive

xcodebuild \
  -exportArchive \
  -archivePath build/WeblesteIOS.xcarchive \
  -exportPath build/export-development \
  -exportOptionsPlist ios/ExportOptions-Development.plist \
  -allowProvisioningUpdates
```

The export options must use the development/debugging export method supported
by the installed stable Xcode version, the selected team, and only registered
development devices. Xcode's Organizer can perform the equivalent development
export interactively.

Acceptance is installation and launch on the target iPhone, not merely creation
of a ZIP with an `.ipa` suffix. Free personal-team provisioning may expire
quickly; a paid developer account provides normal development provisioning.

## 12. Staged implementation plan and acceptance criteria

### Stage 0 — Make the current web release reproducible

Work:

- reconcile README, UI text, projects, Makefile, and CI on .NET 10;
- repair or remove the stale local-NuGet `replaceruntime.sh` path;
- pin an exact build environment and dependency revisions;
- make generated-glue patches fail unless each expected match count is exactly
  correct;
- support Apple Silicon through either portable scripts or a pinned Linux
  container;
- produce a release manifest in `artifacts/webleste-web/`.

Acceptance:

- a clean checkout produces validated `artifacts/webleste-web/` with one
  documented command after bootstrap;
- two clean builds use the expected toolchain and have explainable output
  differences;
- all three generated JavaScript patches and the P/Invoke patch report exactly
  the expected match counts;
- the split WASM loader can fetch all fragments and stops on a real 404;
- a content audit confirms no proprietary Celeste files in the output.

### Stage 1 — Physical WebKit capability gate

Build the smallest possible native shell and bundled probe page, not Celeste.

Acceptance on the iPhone 15 Pro Max:

- URL is exactly `http://127.0.0.1:38657/`;
- server is unreachable via the phone's Wi-Fi address;
- all required headers are visible on document, worker, JavaScript, WASM, and
  error responses;
- `isSecureContext === true`;
- `crossOriginIsolated === true`;
- `SharedArrayBuffer` exists and a shared-memory WASM worker test passes;
- a 16-worker creation/stress test completes;
- an HTML canvas transfers to a worker and renders WebGL 2 visibly;
- OPFS async and worker synchronous read/write tests pass across app relaunch;
- Cache Storage and streaming fetch work;
- Web Audio starts from a user gesture and resumes after interruption;
- a paired Bluetooth controller appears in `navigator.getGamepads()`.

Failure of cross-origin isolation triggers the remote HTTPS fallback probe
before further implementation.

### Stage 2 — Native shell and bundled Webleste loading

Work:

- add the SwiftUI/UIKit shell, fixed landscape configuration, server, persistent
  web view, navigation policy, diagnostics, and lifecycle handling;
- bundle the audited `artifacts/webleste-web` release;
- add an iOS frontend mode with analytics and game-download features disabled.

Acceptance:

- setup UI loads in Airplane Mode from the fixed origin;
- no request leaves the device during vanilla setup/startup;
- WebContent termination produces a recoverable error rather than data loss;
- repeated foreground/background cycles keep or deliberately restore the page;
- the IPA resource audit remains free of game content.

### Stage 3 — Legal local import and vanilla patching

Work:

- native `.tar` picker and secure staging;
- streaming, validated extraction into OPFS;
- progress/cancellation/recovery;
- `PatchCeleste(false)` only.

Acceptance:

- a valid FNA archive imports without network access;
- invalid/malicious archives are rejected without writing outside staging/OPFS;
- interrupted import can be safely retried;
- `CustomCeleste.dll`, the required Content tree, and `.ContentExists` are
  present;
- imported bytes survive termination, reboot, and app upgrade;
- no Steam/Everest/game-content download endpoint is invoked.

### Stage 4 — Vanilla gameplay

Acceptance on the target phone:

- reaches the vanilla Celeste title screen;
- completes a new-save flow and enters playable gameplay;
- Bluetooth controller movement, confirm/cancel, pause, triggers, and reconnect
  behave correctly;
- graphics render with correct aspect ratio in both landscape directions;
- audio is audible, synchronized, and recovers from route interruption;
- a save persists across full app termination/relaunch;
- a 30-minute gameplay run has no WebContent crash, jetsam, deadlock, runaway
  memory growth, or unrecoverable WebGL context loss;
- peak memory, frame pacing, thermal state, and battery impact are recorded.

### Stage 5 — IPA packaging and sideload validation

Acceptance:

- reproducible unsigned IPA is created from the Release device `.app`;
- development-signed IPA exports using the selected stable Xcode;
- the signed IPA installs and launches on the registered iPhone;
- bundle ID, display name, iOS 17 minimum, and landscape-only orientations are
  correct;
- unzip/content scan confirms the IPA contains Webleste runtime files but no
  proprietary Celeste files.

### Stage 6 — Deferred features

Only after all vanilla criteria pass:

1. evaluate Everest without enabling automatic game downloads;
2. test mod import and memory impact;
3. design touch controls;
4. consider native GameController bridging only if WebKit/SDL mapping is
   inadequate.

## 13. Assumptions requiring a physical iPhone test

- `WKWebView` treats loopback HTTP as a secure context on the target iOS build.
- COOP/COEP on loopback make the embedded page cross-origin isolated.
- `SharedArrayBuffer`, Atomics, and .NET/Emscripten WASM threads work in the
  embedded view, not just Safari.
- Sixteen initial pthread workers are allowed and beneficial on the device.
- The exact .NET 10 WASM/SIMD/exception-handling binary validates in iOS WebKit.
- The generated canvas-transfer patch works with iOS 17 worker WebGL 2.
- SDL 3/FNA3D can create and retain the expected WebGL 2 context.
- The WebContent process can survive Webleste's actual peak memory without
  jetsam.
- Nearly-4-GiB maximum WASM memory configuration does not cause early
  reservation/allocation failure.
- WasmFS's OPFS backend and its worker synchronization do not deadlock.
- The downloaded custom Emscripten SDK contains fixes represented by the
  currently unused Emscripten patch files.
- OPFS handles, writable streams, synchronous access handles, directory
  iteration, and symbolic-link-backed WasmFS behavior all work as expected.
- Default `WKWebsiteDataStore` retains the same OPFS after terminate, reboot,
  upgrade, and WebContent process replacement.
- The origin receives enough quota for the full FNA Content tree, patched
  binary, and saves.
- `navigator.storage.persist()` behavior is adequate, or export/backup is a
  sufficient mitigation if it is refused.
- Cache Storage is available and does not fail the top-level frontend import.
- The static server can bind only `127.0.0.1:38657` without an unwanted Local
  Network permission prompt.
- `NSAllowsLocalNetworking` is sufficient for HTTP to `127.0.0.1` on iOS 17+.
- Port `38657` remains available across launches; failure behavior is clear.
- Streaming and MIME handling work for every .NET resource and split WASM
  fragment.
- Missing fragments return a 404 and are not rewritten to the SPA entry point.
- Web Audio and the FMOD main-thread glue patch work after a user gesture.
- Audio resumes after Control Center, calls, Siri, screen lock, Bluetooth route
  changes, and app backgrounding.
- A paired controller is exposed through WebKit's Gamepad API in `WKWebView`.
- SDL 3 recognizes the controller and maps every control needed by Celeste.
- Controller disconnect/reconnect and app resume do not leave SDL input stuck.
- Native document picker security-scoped URLs can stream archives of the
  expected size without excessive memory use.
- The JS/native import protocol handles cancellation and low-disk conditions.
- App foreground/background transitions do not corrupt OPFS or leave worker
  locks held.
- WebGL context loss and WebContent termination can be detected and recovered.
- Landscape orientation, safe areas, Dynamic Island, and fullscreen canvas
  sizing are correct on iPhone 15 Pro Max.
- Sustained frame pacing and thermal behavior are acceptable for real gameplay.
- A development-signed build has the same WebKit behavior as a debug build.

## Highest-risk blocker

The highest-risk blocker is the **combined physical-device viability of the
existing multithreaded .NET WASM renderer inside `WKWebView`**: loopback
cross-origin isolation must expose shared memory; worker-side OffscreenCanvas
WebGL 2 must work through the generated transfer hack; and the WebContent
process must survive roughly 600 MiB–1 GiB or more without jetsam. Failure in
any one of those areas prevents vanilla Celeste from starting without a major
runtime rearchitecture.
