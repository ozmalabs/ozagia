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
writers. Keep the previous directory, manifest and trusted pin. For rollback
in digest mode only,
stop the application, run `check` against the previous directory with its
manifest and pin, export that directory as `OZAGIA_NATIVE_DIR`, then restart.
The workspace reads the environment directly. To check at launch, supply
`--runtime-manifest manifest.json --runtime-sha256 "$pin"` with the independently
trusted digest. Without verification options there is no automatic preflight.

The helper validates a bounded canonical USTAR stream against fixed headers,
sizes, file digests and modes. It writes only `host.so`,
`libozma_widget_intent.so`, `ozagia-resolve` and the pinned MIT `SDK-LICENSE`
in a private staging directory, probes host symbols and adjacent SDK loading,
then renames into a fresh destination. `check` rejects extra entries, links,
unsafe modes and byte changes before loading code. The Qt drill separately
exercises resolver admission and the v4 callback. `pack` loads trusted build
outputs; the builder must establish SDK provenance. The SDK commit is a builder
assertion, not independently recoverable from the ELF files. No product signing,
release, redistribution clearance or cross-distribution support are claimed.
Qt and transitive dependency licensing still require review before distribution.

## Cycle 11 · Signed upgrade drill

Signed mode requires the optional Python `cryptography` library (tested with
51.0.1). Digest mode still uses the standard library and schema 1. Schema 2 adds
a positive integer `version` below 2^63. Ed25519 signs the exact manifest bytes,
including the archive digest, file metadata and runtime contract. The detached
signature is 64 raw bytes. Supply the trusted PEM public key independently of
the package. The printed digest from signed `pack` is for inspection; `--sha256`
cannot authorize a schema 2 manifest.

Example local drill with a disposable key in a new private scratch directory.
Run in Bash from the checkout with the cached build and `cryptography` available.
Keep the private PKCS#8 PEM on the builder. Only the archive, manifest and
signature travel together. In this simulation both roles share a machine.

```bash
set -eu
umask 077
work=$(mktemp -d /tmp/opencode/n8-sign.XXXXXXXX)
trap 'rm -rf "$work"' EXIT
openssl genpkey -algorithm ED25519 -out "$work/private.pem"
openssl pkey -in "$work/private.pem" -pubout -out "$work/public.pem"
helper=(.venv/bin/python -I scripts/native_runtime.py)
source_dir=~/.cache/ozagia/native-00f7f426a5f4f604c73494000abb641896a26715
# Consumer bootstrap: exclusively create the floor ONCE per trusted stream.
(set -C; printf '0\n' > "$work/floor")
for version in 1 2; do
  base="$work/$version"
  "${helper[@]}" pack "$source_dir" "$base.tar" "$base.json" \
    --version "$version" --signing-key "$work/private.pem" --signature "$base.sig"
  trust=(--public-key "$work/public.pem" --signature "$base.sig" --state "$work/floor")
  "${helper[@]}" install "$base" "$base.tar" "$base.json" "${trust[@]}"
  "${helper[@]}" check "$base" "$base.json" "${trust[@]}"
done
```

Use the same persistent, private mode-0600 state file for all installs and
checks outside this disposable drill. Missing or malformed state fails closed.
Both commands lock the state directory and advance the floor atomically after
the authenticated runtime passes its probe. Reusing a version requires identical
manifest bytes. Lower versions and conflicting builds fail before loading code.
The floor advances before the final install rename; if publication fails, retry
the identical manifest at a fresh destination. To restore prior code, sign it
with a higher version. Bootstrap accepts any valid signed version; establish the
first version through a trusted channel to avoid replay on first use.

Protect the helper, public key, state and launch environment independently.
Restoring an old state file, switching to legacy digest packages or launching
without verification options bypasses this local policy. There is no hardware
counter or mandatory enforcement. No production keys or release artifacts were created.

### Verify when starting the workspace

Use the installed wheel's verification options for each launch. In the signed
example above, run this before leaving the scratch shell:

```sh
OZAGIA_NATIVE_DIR="$work/2" ozagia-workspace --demo --section settings \
  --runtime-manifest "$work/2.json" --runtime-public-key "$work/public.pem" \
  --runtime-signature "$work/2.sig" --runtime-state "$work/floor"
```

Open **Native runtime** for the startup result. The report contains the version,
SDK, ABI, platform and file digests. It omits paths and key material. The check
runs before opening the workspace, including for terminal and JSON modes if
requested. A successful signed check can advance the private version state.
Keep the verified directory and loader environment trusted through launch;
this checks files at startup and does not monitor later replacements.

Cycle 11 checks: 27 unit cases passed plus Ruff. The CLI reproduced the schema 1
pin above and installed and checked versions 1 and 2 of the same cached build
with an ephemeral Ed25519 key. A mismatched signature and subsequent version 1
check were rejected. Unit tests also changed synthetic host bytes between
versions and covered conflicting versions, rollback on install, tampering,
missing or damaged state and a failed probe.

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

The original digest drill installed the wheel offline with
`--no-build` into a fresh venv outside the checkout. It used a disposable home,
isolated Python and an unusable `PATH` inside the Qt process. Previous,
relocated candidate (path with a space), and restored previous each returned
`surface=qt`, `generation=2`, `focus=new` after a timed refresh. A flipped
archive byte failed installation and an appended resolver byte failed `check`.
Rollback exercised two independent installations of the same build; no
cross-version migration was attempted.
