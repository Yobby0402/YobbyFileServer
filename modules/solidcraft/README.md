# SolidCraft Web integration

Upstream revision: `3810ca50e5ec3be4ddeccff83e4248135809290f` (0.43.0).
The user confirmed maintainer permission for embedding and the host file bridge on 2026-11-16.

`host-files.patch` adds a small Rust bridge to the existing editor embed. It keeps
SolidCraft's original native design serializer, engine commands and undo history.
Only `?embed=editor` exposes `hostFiles`. No upstream pull request or message is sent
by this integration.

From the repository root, with Docker running:

```text
python scripts/build_solidcraft.py
```

The build pins Rust 1.99.1 and Trunk 0.21.14, verifies the source archive, applies the
patch and builds with Cargo's lockfile. Linux Docker volumes cache sources,
dependencies and compiler output. The first build requires internet access;
the resulting browser runtime and fonts are served locally. The source cache
marker must match the pinned revision; changing versions requires a deliberate
source refresh and a reviewed patch.

The installer validates the Web entry and WASM output, installs to
`static/solidcraft/`, and retains an existing runtime in `build/solidcraft-previous/`.
Review or move the previous backup before another install. The generated runtime
is ignored by Git; the build scripts, patch and licenses in the generated output
provide its provenance. `--build-only` leaves the output in the Docker cache.

Verification uses the actual Flask HTTP boundary and the live browser editor:

```powershell
cd modules/workbench
$env:YFS_CAD_REAL='1'
npm test -- --project=chromium e2e/cad-runtime.spec.ts
```

The ordinary CAD tests use an explicitly named editor contract double. They do
not replace this native-format and geometry test. The real test creates a bracket
with two holes, checks analytic volume in mm³, saves and reopens the native file,
changes dimensions, exports STEP/STL, and imports STEP with the source preserved.
It blocks non-local network requests throughout the modeling flow.

For changes to this patch, also follow upstream's `cargo xtask ci` checks and
record any environment or upstream failures. See `docs/SOLIDCRAFT.md` for the
host contract, deployment status and acceptance results.
