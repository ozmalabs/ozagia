# Managed signed workspace startup

`ozagia-managed-workspace --demo --section settings` reads one machine policy,
`/etc/ozagia/native-runtime.toml`. There is no search path, user policy,
environment selector or CLI selector. `--help` alone needs no policy. Example
for a Linux x86-64 deployment with one dedicated, unprivileged workspace account:

```toml
directory = "/opt/ozagia/runtime/2"
manifest = "/etc/ozagia/runtime/2.json"
signature = "/etc/ozagia/runtime/2.sig"
public_key = "/etc/ozagia/runtime/release.pem"
state = "/var/lib/ozagia/workspace/floor"
```

Provision these inputs independently of the caller:

- The policy (at most 16 KiB) takes exactly these five strings. Use absolute
  paths with no symlinks, traversal, redundant separators or dot components.
  Files must be regular and singly linked. Root must own the policy, runtime
  directory and contents, manifest, detached signature, trusted Ed25519 PEM
  public key and all ancestors, with no group or other write permission.
  Keep the private signing key off the workstation. The runtime must already
  exist; finish any interrupted installation separately before launch.
- The **only ownership exceptions** are the pre-existing floor (0600) and
  its dedicated directory (0700), both owned by the effective workspace UID.
  Root controls the enclosing directory. The signed helper locks the private
  directory and can atomically replace the floor. Keep that path and its
  contents across releases. A new `0\n` floor accepts any signed version;
  initialize against a trusted current release before allowing use. See the
  [runtime procedure](native-runtime.md) for file modes and version semantics.

The launcher rejects even empty variables starting with `OZAGIA_NATIVE_`,
`OZAGIA_RUNTIME_`, `OZAGIA_MANAGED_`, `LD_`, `PYTHON`, `QT_`, `QML` or
`GLIBC_TUNABLES`. Start it with a controlled environment. It supplies the
five validated paths to the [verified launcher](native-verified.md) for the
duration of the workspace, including host loading. That launcher rejects
runtime flags, abbreviations, attached values and `--`. All presentations
use the same signature, version, installed-file and probe checks before
workspace construction. Successful inspection can advance the floor.

## Enforcement still required

This command does not install anything or enforce its own use. OS policy must
protect the entry point, interpreter, imports, loader, dependencies, Qt plugins,
mounts and launch environment **before process startup**. Python checks happen
after interpreter and loader initialization. Environment rejection covers only
the listed names. Restrict alternate launch paths and access to the account;
any process with that UID can reset its floor. Run without elevated privileges.
Protect files through use and coordinate updates: path checks and later opens
are separate, and verification runs once. Workspace data sources, display and
service connections still require independent trust and access controls.

## Disposable check

` .venv/bin/python -m pytest -q tests/test_native_managed.py tests/test_native_verified.py `
passed 81 tests. The managed fixture substitutes a temporary filesystem root,
policy location and operator UID in process. It exercises the real parser,
Ed25519 verification, installed-file comparison and floor replacement, with
synthetic ELF headers, a fixture license digest, a stub probe and a UI callback.
It checks unsafe ownership, modes, links, overrides, downgrade, invalid signature
and changed runtime bytes. No system policy, installed command or Qt session
was exercised.
