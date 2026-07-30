<img src="frontend/public/app.webp" width=100 align="left">

<h1>Webleste</h1>

<br>

A mostly-complete port of Celeste (2018) to WebAssembly, with full support for Everest mods. Powered by [FNA-WASM-Build](https://github.com/r58playz/FNA-WASM-Build) and [MonoMod.WASM](https://github.com/r58Playz/MonoMod).

![Webleste demo image](assets/demo.png)
<sup><i>Strawberry Jam</i> running in Webleste</sup>

## Limitations

- Loading the game consumes 600M or so of memory, which is still around 3x lower than the original port, but it is still too much for low end devices.
- You may encounter issues on Firefox.

## I want to build this

On Apple Silicon macOS, provision the pinned repository-local Node 22, pnpm,
and .NET 10 toolchain without changing your shell configuration:

```sh
./scripts/bootstrap-web-toolchain.sh
```

Mono must already be installed. The statics release includes a frozen Linux
x86-64 Emscripten toolchain. On Apple Silicon the build keeps its custom
Emscripten sources/cache and selects the matching arm64 host tools from the
pinned .NET workload, so the complete native build is:

```sh
./scripts/build-web.sh --clean
```

The same commands support Linux x86-64. A digest-pinned, headless container
fallback is available for a host on which the native Emscripten preflight
cannot run:

```sh
./scripts/build-web-container.sh --clean
```

Docker is optional and Docker Desktop is neither installed nor required.

The validated release is written atomically to
`artifacts/webleste-web/`; the intermediate Vite output remains at
`frontend/dist/`. Validate or serve an existing release with:

```sh
./scripts/validate-web-build.sh artifacts/webleste-web
./scripts/serve-web-build.sh --verify artifacts/webleste-web
./scripts/serve-web-build.sh artifacts/webleste-web
```

The dependency lock pins every downloaded statics asset by hash, all source
checkouts by commit, and the .NET runtime/workload versions. The custom
FNA-WASM-Build runtime is transactionally substituted into the restored
multithreaded browser-WASM NuGet pack because Webleste depends on runtime
changes that are not present in the stock pack. Generated JavaScript and
P/Invoke mutations use exact match-count checks: a changed generator is a hard
build incompatibility that must be inspected, not silently skipped.

The release contains the loader and runtime only. It does not contain Celeste
game files; each user must import files from a legally owned FNA copy.

## I want to figure out how this works

- The native dotnet WASM support is used to compile a loader program to WASM
  - `loader/Celeste.cs` loads a patched Celeste assembly and exports a function that polls its main loop
  - `loader/Patcher.cs` runs MonoMod on celeste assemblies provided by the user to patch it for WASM
  - `patcher/` has the source for the `MonoMod.Patcher` mod used for WASM patches
- A WASM port of MonoMod is used to provide detours/hooks to Everest and other runtime mods, it functions completely on the IL level and is mono specific
- FMOD pthread builds are used for audio, with slight patching of the bindings so that using FMOD 2 works
- The game canvas is transferred to dotnet's "deputy thread" and all rendering is done from there through FNA's OpenGL driver

For a deeper dive into how we made this and [the Terraria web port](https://github.com/MercuryWorkshop/terraria-wasm), check out the [writeup](https://velzie.rip/blog/celeste-wasm).

## I want to port this to a newer version of Celeste (once it exists)

1. Fix any issues with the hooks
2. Make a PR!
