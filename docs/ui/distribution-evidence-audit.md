# Distribution evidence audit

Scope: D1 packaging and runtime-resource evidence for the current checkout.
This is a source and artifact inspection, not a release acceptance check. No
tests were run.

## Confirmed from source

- `pyproject.toml` selects `hatchling.build` (`[build-system]`) and declares
  the wheel package root as `src/ozagia` (`[tool.hatch.build.targets.wheel]`).
  It declares 41 console scripts in this checkout. The current working diff
  adds `ozagia-recipe`; this audit therefore describes the dirty checkout,
  not an immutable release commit.
- `.github/workflows/release.yml` builds wheel and sdist with
  `uv build --wheel --sdist -o dist .`, then consumes the wheel to create four
  self-contained bundles: Linux x64/arm64 and macOS x64/arm64. Each bundle job
  runs `scripts/release/smoke.sh`. The release job hashes published assets in
  `SHA256SUMS`.
- `scripts/release/build_bundle.py` installs that wheel, with pinned extras,
  into a pinned standalone CPython using `pip --only-binary :all:`. It stages
  bundle contents under a temporary directory. The bundle smoke is the
  existing installation-level check; it is not equivalent to checking wheel
  and sdist contents by source inspection.
- `install` validates downloaded bundle and OpenCode digests before switching
  the `current` link. Its source removes the previous version directories
  after activation (lines 162–170 and 227–229). `docs/release.md` requires
  rollback rehearsal for interrupted upgrades and recovery; that rehearsal is
  not evidenced by this audit.
- `docs/ui/runtime-assets.tsv` enumerates 114 non-Python package resources.
  Package code and configuration reference resources such as console web
  files, task/process specs, profiles, plugin scripts, and research catalogs.

## Disposable artifact inspection

Built both artifacts to `/tmp/ozagia-dist-audit.hT3FGQ` with:

```sh
tmpdir=$(mktemp -d /tmp/ozagia-dist-audit.XXXXXX)
uv build --wheel --sdist --out-dir "$tmpdir" .
```

No repository output directory was used. The produced artifacts were:

| Artifact | Size | SHA-256 |
|---|---:|---|
| `ozagia-0.1.5.dev0-py3-none-any.whl` | 4,563,388 bytes | `06da28d307d10826e1f639ed75a6e4d16b8bb752bc33c331448456b0ef89de06` |
| `ozagia-0.1.5.dev0.tar.gz` | 190,154,798 bytes | `da5a03b4551801b4fd89263d9c4ea8c0315f9270ff06c1836c7fb87d1439b190` |

Inspected ZIP and tar member names and compared every path in the current
114-row runtime asset ledger. All 114 paths were present in both artifacts;
the wheel included the current console HTML and its referenced CSS/JS paths.
Representative task, process, model profile, and console resources were also
present. This establishes inclusion for these two artifacts from this dirty
checkout and Hatchling configuration. It does not establish a published
release's contents, behavior through each feature-specific resource lookup,
or future source changes' inclusion.

The wheel was installed with `uv pip install --no-deps` into a temporary
CPython 3.12 venv under `/tmp`. An inventory-driven `importlib.resources`
check opened every ledger path through the installed `ozagia` package:
`checked=114 missing=0`. The temporary venv was removed on command exit. This
verifies package resource visibility for this wheel, but not each subsystem's
feature-specific loader or installed CLI behavior.

The sdist is large (about 190 MB). A file-list review found it includes
`addins/opencode/node_modules/` and ignored evaluation-run payloads, including
32,473,320-byte `bin/python` and `bin/python3` files under
`docs/results/intent_to_outcomes_hyperqwen_frame_replication_2026-12-04/`
run artifacts. The same paths are ignored/untracked in the live checkout, yet
appear in the generated sdist. The tar listing contains 8,577 members matching
the inspected `bin/python*`, `node_modules/`, and one evaluation-data patterns
search; this count is limited to those patterns, not a complete inventory of
unwanted contents. No ignored local data was removed or changed.

This is a concrete source-distribution scope risk, not merely an unexplained
size. Before release, configure an explicit sdist file allowlist/exclusions
and rebuild from a clean disposable checkout; confirm the desired source files
remain buildable while ignored environments, dependencies, and evaluation
artifacts are absent.

## Missing evidence and exact follow-up checks

1. **Release-commit artifact evidence.** Build from the exact release commit
   in a clean checkout, not this dirty workspace:

   ```sh
   AUDIT_TMP=$(mktemp -d /tmp/ozagia-release-dist.XXXXXX)
   uv build --wheel --sdist --out-dir "$AUDIT_TMP/dist" .
   ```

   Record commit, tool versions, artifact names, sizes and SHA-256. Inspect
   members with `unzip -l "$AUDIT_TMP/dist/"*.whl` and
   `tar -tzf "$AUDIT_TMP/dist/"*.tar.gz`. Compare expected runtime paths from
   `docs/ui/runtime-assets.tsv` against wheel paths prefixed `ozagia/` and
   sdist paths prefixed `*/src/ozagia/`; fail on a missing path. Also check
   that the console HTML references files present in that same wheel.
2. **Installed entrypoint and feature-loader behavior.** Resource visibility
   for all 114 paths passed in a temporary venv as recorded above. Run the
   package's documented installed entrypoint checks, including `ozagia
   --version` and the existing release smoke for each supported bundle
   platform. Archive membership alone does not show that code resolves the
   files correctly.
3. **Source archive scope and usability.** Add an explicit sdist inclusion
   policy that excludes `node_modules`, evaluation run environments and other
   non-source artifacts while retaining the files needed to build from source.
   Rebuild in a clean disposable checkout, extract the sdist, build a wheel
   from that extracted tree, and repeat the member/resource comparison.
4. **Published artifacts and rollback.** After a draft release exists,
   independently download its wheel, sdist, four bundles and `SHA256SUMS`;
   verify all hashes and repeat member checks. Run the documented clean
   install/reinstall/uninstall smoke and the release rollback rehearsal,
   including interrupted upgrade and recovery, on all four targets. Current
   source and local artifact inspection do not prove those runtime outcomes.
5. **Rust distribution contract.** No complete Rust package/target/feature
   manifest or Rust installer is present in the inspected release config.
   Before cutover, define wheel/source compatibility, runtime asset ownership,
   all supported targets, bundle/update identity, signed/checksummed
   artifacts, and an exercised paired-version rollback path. Python release
   behavior does not establish these Rust gates.

## D1 status

The earlier statement that wheel and sdist inclusion was wholly unverified is
superseded for the current dirty-checkout build: all 114 ledger assets were
confirmed in both disposable artifacts. Clean release-commit reproducibility,
installed lookup behavior, sdist scope, published artifact verification and
Rust distribution/rollback evidence remain open. D1 remains in progress.
