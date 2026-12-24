# Signed workspace launcher

`ozagia-verified-workspace` requires a signed runtime on every workspace launch,
including `--json`, `--intent` and `--terminal`. Use the installed command with
five absolute paths supplied by a trusted launcher. For example, after the
[signed runtime drill](native-runtime.md), in the same scratch shell:

```sh
OZAGIA_NATIVE_DIR="$work/2" \
OZAGIA_RUNTIME_MANIFEST="$work/2.json" \
OZAGIA_RUNTIME_PUBLIC_KEY="$work/public.pem" \
OZAGIA_RUNTIME_SIGNATURE="$work/2.sig" \
OZAGIA_RUNTIME_STATE="$work/floor" \
ozagia-verified-workspace --demo --section settings
```

Use ordinary workspace options for data sources and presentation. The launcher
rejects runtime flags, including abbreviated and `--option=value` overrides,
and the `--` terminator. Missing, empty, relative or `..` paths fail before
dispatch. `--help` alone prints usage without opening a workspace.

The workspace checks the Ed25519 signature, version floor, installed files and
runtime probe before constructing a workspace. Settings → Native runtime shows
the signed version. Failure stops startup; there is no retry with a digest,
an older version or unchecked files. Keep the same private mode-0600 state file
across releases. A successful check can advance it even for JSON output. A
fresh floor accepts any valid signed version, so provision it from a trusted
release and protect it against resets.

This policy covers this launcher only. `ozagia-workspace` remains independently
available. Operators must protect the environment, interpreter, installed code,
public key, state, loader and runtime paths through use. Changing those inputs
or replacing files after verification can bypass the check. There is no OS
enforcement or continuous monitoring.

`tests/test_native_verified.py` exercises the real workspace parser, signature
check and state updates with synthetic file contents, a stub probe and a UI
callback. It checks rejection before workspace construction and does not load Qt.
