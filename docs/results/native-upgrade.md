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
.venv/bin/ruff check --no-cache scripts/native_upgrade.py tests/test_native_upgrade.py
```

Both invocations passed; pytest reported **1 passed in 14.45s** and Ruff passed.
Archive SHA-256 from the pytest run (independent rebuilds produced different hashes):

```text
v1  e00fc22934cea09f4b38562c1a5fdb4cb49dc781fe1c91b45ef9f4af1ecc4adb
v2  11204f61ae5b13aa144d8aa0638a981db5633423b9d02da46c1970f4596eee6f
v3  e00fc22934cea09f4b38562c1a5fdb4cb49dc781fe1c91b45ef9f4af1ecc4adb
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
| Kill v2 before floor replacement | 1 | No v2 directory; v1 still launched and rendered. |
| Kill retry before publishing v2 directory | 2 | No v2 directory; installer and verified launcher refused signed v1. |
| Retry exact signed v2 | 2 | Verified menu and Qt passed. |
| Sign original build as v3 and install | 3 | Installer and launcher refused both earlier versions. v3 matched v1 archive and installed files, launched and rendered. |

The post-floor interruption creates an availability gap until an operator retries
the matching release or installs a higher authorized version. The drill never
reset the floor. It tests process death, not power-loss durability. The same
local account owns the trust directory; this does not establish protection
against that account replacing state. No production signing, automatic cutover,
SDK revision change or cross-machine compatibility was exercised. All keys,
builds, installations and staging debris lived under `/tmp/opencode` and were removed.
