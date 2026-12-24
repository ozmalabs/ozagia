# N8 · Offline Linux native runtime

The existing Ozagia wheel can run the Qt host and resolver from a separate,
movable directory. This drill used Linux x86-64, glibc 2.39, Qt 5.15.13,
CPython 3.14.8 and `ozagia-0.1.5.dev0`. It exercised one machine. The consumer
needs compatible system libraries (including libstdc++, libgcc, Qt5 Core, Gui,
Widgets, Test and the XCB platform plugin), `/proc`, an executable filesystem
and an X display. Headless validation uses `xvfb-run` and xauth. No SDK source,
Qt headers, Cargo, C++ compiler or network access is required by the runtime.

## Trust and installation

Obtain the wheel, dependencies and standalone `scripts/native_runtime.py` from
a trusted source. Transfer `runtime.tar` and `manifest.json` offline. Obtain
the **manifest SHA-256 independently**, e.g. from an authenticated builder
record. A digest calculated from an incoming manifest cannot authenticate it.
The local drill's pins apply only to these exact bytes:

* SDK `00f7f426a5f4f604c73494000abb641896a26715`, Qt 5, `host_step_v4` plus
  the `host_step_v3` entry point used for ordinary frames.
* Manifest `49af5269be1f4bdc04073b53781615097fb4c3a7630720e353c34c9da7a532e5`.
* Archive `2b241f98f9bdb745c2efeed515e9459a5c8219b709561eeb15ff8fda09b16b03`.

From a directory containing the trusted helper and transferred files, with
the matching wheel already installed in the active Python environment:

```sh
set -eu
pin=49af5269be1f4bdc04073b53781615097fb4c3a7630720e353c34c9da7a532e5
root="$HOME/.local/share/ozagia/runtimes"
mkdir -p -m 700 "$root"
next="$root/$pin"
python -I native_runtime.py install "$next" runtime.tar manifest.json --sha256 "$pin"
python -I native_runtime.py check "$next" manifest.json --sha256 "$pin"
export OZAGIA_NATIVE_DIR="$next"
echo '{"title":"Offline","rows":[]}' | xvfb-run -a python -I -m ozagia.native_host render --stdin
```

Use a private directory and trusted loader environment, with no concurrent
writers. Keep the previous directory, manifest and trusted pin. For rollback,
stop the application, run `check` against the previous directory with its
manifest and pin, export that directory as `OZAGIA_NATIVE_DIR`, then restart.
The wheel reads the environment directly; repeat `check` before launch because
the wheel does not enforce package verification or reload mapped libraries.

The helper validates a bounded canonical USTAR stream against fixed headers,
sizes, file digests and modes. It writes only `host.so`,
`libozma_widget_intent.so`, `ozagia-resolve` and the pinned MIT `SDK-LICENSE`
in a private staging directory, probes host symbols and adjacent SDK loading,
then renames into a fresh destination. `check` rejects extra entries, links,
unsafe modes and byte changes before loading code. The Qt drill separately
exercises resolver admission and the v4 callback. `pack` loads trusted build
outputs; the builder must establish SDK provenance. The SDK commit is a builder
assertion, not independently recoverable from the ELF files. No signatures,
release, redistribution clearance or cross-distribution support are claimed.
Qt and transitive dependency licensing still require review before distribution.

## Reproduce from the Ozagia checkout

Use the existing trusted `native_host_build.sh` outputs and a populated uv
cache. The scratch directory holds the local artifacts only. The printed pin
must match the expected record for this run; rebuilt binaries may differ.

```sh
set -eu
out=$(mktemp -d /tmp/opencode/n8.XXXXXXXX)
.venv/bin/python scripts/native_runtime.py pack \
  ~/.cache/ozagia/native-00f7f426a5f4f604c73494000abb641896a26715 \
  "$out/runtime.tar" "$out/manifest.json"
uv build --offline --wheel --out-dir "$out"
TMPDIR=/tmp/opencode .venv/bin/python scripts/native_runtime_drill.py \
  "$out/ozagia-0.1.5.dev0-py3-none-any.whl" "$out/runtime.tar" "$out/manifest.json" \
  --sha256 49af5269be1f4bdc04073b53781615097fb4c3a7630720e353c34c9da7a532e5
.venv/bin/python -m pytest -q tests/test_native_runtime.py
.venv/bin/ruff check scripts/native_runtime*.py tests/test_native_runtime*.py
```

Passed: 18 unit cases and Ruff. The drill installed the wheel offline with
`--no-build` into a fresh venv outside the checkout. It used a disposable home,
isolated Python and an unusable `PATH` inside the Qt process. Previous,
relocated candidate (path with a space), and restored previous each returned
`surface=qt`, `generation=2`, `focus=new` after a timed refresh. A flipped
archive byte failed installation and an appended resolver byte failed `check`.
Rollback exercised two independent installations of the same build; no
cross-version migration was attempted.
