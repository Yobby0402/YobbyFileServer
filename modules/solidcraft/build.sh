#!/bin/sh
set -eu

revision=3810ca50e5ec3be4ddeccff83e4248135809290f
archive_sha=29878fb9fed2a27deafe209ff200df7b3fe4ad1b94159e0d26c75527d3c5e4c2
cache=/src/target
source_dir=$cache/source
mkdir -p "$cache" "$source_dir"
if [ ! -f "$cache/upstream.tar.gz" ]; then
    curl --fail --location --retry 3 --output "$cache/upstream.tar.gz.part" \
        "https://codeload.github.com/tangency-labs/solidcraft/tar.gz/$revision"
    mv "$cache/upstream.tar.gz.part" "$cache/upstream.tar.gz"
fi
printf '%s  %s\n' "$archive_sha" "$cache/upstream.tar.gz" | sha256sum --check
if [ ! -f "$source_dir/.yobboy-source" ]; then
    tar -xzf "$cache/upstream.tar.gz" --strip-components=1 -C "$source_dir"
    printf '%s\n' "$revision" > "$source_dir/.yobboy-source"
fi
test "$(cat "$source_dir/.yobboy-source")" = "$revision"
cd "$source_dir"
if ! git apply --reverse --check /host/modules/solidcraft/host-files.patch 2>/dev/null; then
    git apply --check /host/modules/solidcraft/host-files.patch
    git apply /host/modules/solidcraft/host-files.patch
fi
rustup target add wasm32-unknown-unknown
if ! command -v trunk >/dev/null 2>&1; then
    cargo install trunk --version 0.21.14 --locked
fi
export CARGO_TARGET_DIR="$source_dir/target"
export CARGO_BUILD_JOBS=3
cd apps/solidcraft-web
trunk build --release --locked --public-url ./
cd "$source_dir"
cp LICENSE-MIT LICENSE-APACHE LICENSE-BRAND ATTRIBUTION.md THIRD-PARTY-LICENSES.txt dist/web/
printf '{"upstream":"%s","host_bridge":1}\n' "$revision" > dist/web/yobboy-build.json
