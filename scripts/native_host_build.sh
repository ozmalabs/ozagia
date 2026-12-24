#!/usr/bin/env bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=${1:-$here/../../ozma-sdk-coherence}
rev=00f7f426a5f4f604c73494000abb641896a26715
out=${OZAGIA_NATIVE_DIR:-$HOME/.cache/ozagia/native-$rev}
mkdir -p "$out"
out=$(realpath "$out")
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
git -C "$repo" archive "$rev" rust native/widget-intent LICENSE | tar -xC "$tmp"
export CARGO_TARGET_DIR="$tmp/target"
sdk=$tmp/rust/ozma-interaction
mkdir -p "$sdk/src/bin"
cp "$here/native_host_resolve.rs" "$sdk/src/bin/ozagia-resolve.rs"
cargo build --locked --manifest-path "$sdk/Cargo.toml" --bin ozagia-resolve
cargo build --locked --manifest-path "$tmp/rust/Cargo.toml" -p ozma-widget-intent
qt=$tmp/native/widget-intent
g++ -std=c++17 -Wall -Wextra -Werror -fPIC -shared -o "$tmp/host.so" \
    -I"$qt" "$here/native_host_qt.cpp" "$qt/qt_capture.cpp" "$qt/qt_render.cpp" \
    $(pkg-config --cflags --libs Qt5Widgets Qt5Test) \
    -L"$tmp/target/debug" -lozma_widget_intent -Wl,-rpath,'$ORIGIN'
for file in "$tmp/target/debug/"{ozagia-resolve,libozma_widget_intent.so} "$tmp/host.so"; do
    # Replace each file atomically so a rebuild cannot truncate a mapped library.
    staged=$(mktemp "$out/.native.XXXXXXXX")
    install "$file" "$staged"
    mv -f "$staged" "$out/$(basename "$file")"
done
install -m644 "$tmp/LICENSE" "$out/SDK-LICENSE"
echo "Installed native inspection host in $out"
