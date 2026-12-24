# Signed native runtime upgrade · 24 December 2026

The local Linux x86-64 rehearsal passed. A single offline wheel
(`ozagia-0.1.5.dev0`, CPython 3.14.8) ran two different sets of compatible
native binaries, then returned to the original bytes under a higher signed version.

## Reproduce from ozagia

Requires warm uv and Cargo caches, Git, Rust, g++, pkg-config, Qt 5 Widgets and
Test development files, GNU strip, Xvfb and xauth. The SDK Git repository must
contain `00f7f426a5f4f604c73494000abb641896a26715`.

```sh
TMPDIR=/tmp/opencode .venv/bin/python scripts/native_upgrade.py --sdk ../ozma-sdk-coherence
TMPDIR=/tmp/opencode OZAGIA_UPGRADE_SDK=../ozma-sdk-coherence .venv/bin/python -B -m pytest -p no:cacheprovider -qs tests/test_native_upgrade.py --tb=short
.venv/bin/ruff check --no-cache scripts/native_{runtime,upgrade}.py tests/test_native_{runtime,upgrade}.py
```

The opt-in pytest invocation passed (**1 passed in 15.27s**) and Ruff passed.
Archive SHA-256 from the pytest run (independent rebuilds produced different hashes):

```text
v1  425ba874e86ed7f7860e87f2364b057c5016911f0666c175e0ec1bf0ed814140
v2  b5bf4384a2c652a5e3bc67aff75861a4c31e768849316f8dda0ed7a31424a2e8
v3  425ba874e86ed7f7860e87f2364b057c5016911f0666c175e0ec1bf0ed814140
```

The installed `ozagia-build-native` archived the pinned SDK into temporary
storage. `strip --strip-unneeded` changed each copied ELF (`host.so`,
`libozma_widget_intent.so`, `ozagia-resolve`); the SDK license stayed intact.
The installed helper probed the ABI and adjacent SDK. Each successful launch
checked the installed `ozagia-verified-workspace --demo --json` eight-row menu
and separately rendered a focused row in Qt under Xvfb/xcb in a fresh process.

## Interruption and recovery

One disposable Ed25519 key signed all three manifests. A single mode-0600 floor
in a private directory started at `0` and bound each accepted version to its
manifest SHA-256. The drill checked the floor before launching each installation.
CPython audit hooks sent SIGKILL to installer children immediately before the
specified rename, leaving staging debris in the disposable tree.

| Event | Floor | Observation |
| --- | --- | --- |
| Install v1 | 1 | Verified menu and Qt passed. |
| Kill v2 before floor replacement | 1 | Verified startup refused missing v2 despite its complete stage; v1 still launched and rendered. |
| Kill retry before publishing v2 directory | 2 | No v2 directory; installer and verified launcher refused signed v1. |
| Delete v2 archive and start verified launcher for v2 | 2 | Launcher published the staged directory (same inode) without another install. Verified menu and Qt passed. |
| Sign original build as v3 and install | 3 | Installer and launcher refused both earlier versions. v3 matched v1 archive and installed files, launched and rendered. |

Signed installation puts the verified stage beside its destination under a
`.ozagia-pending-` name derived from the state path, absolute destination and
exact signed manifest. The state directory lock covers floor replacement and
publication. On the next signed `check` or verified startup for that missing
destination, the helper authenticates the manifest again and requires an exact
floor match. It reconstructs the canonical archive and manifest from the stage,
checks contents, modes and links, then probes the ABI before renaming. It also
verifies the published runtime. Digest mode never discovers pending installs.

Keep the destination parent private and stable. A missing or damaged stage
fails closed; install the same signed release at a fresh path or a higher signed
version. Earlier abandoned random temporary directories are never searched.
The drill never reset the floor. It tests process death, not power-loss durability. The same
local account owns the trust directory; this does not establish protection
against that account replacing state. No production signing, automatic cutover,
SDK revision change or cross-machine compatibility was exercised. All keys,
builds, installations and staging debris lived under `/tmp/opencode` and were removed.
