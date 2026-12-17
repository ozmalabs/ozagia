# Packaging and optional capability audit

Static audit of the current `pyproject.toml`, release workflow, installer and
optional integrations. Candidate Rust crate/features are migration proposals.
This does not certify an installable Rust distribution.

## Optional dependency families

| Capability | Python extra/tooling | Proposed Rust boundary and missing-capability behavior |
|---|---|---|
| Language parsing | `treesitter`, `lang-*` for Python, Rust, Lua, TypeScript, Go, Java, C/C++, Kotlin and Swift | Per-language `ozagia-index` and `ozagia-edit` features. Missing grammar remains a clear unavailable/error state; do not cache false results. |
| Language servers and lint | `lsp`, `lang-python`; Pyright, Ruff, rust-analyzer, clangd, TypeScript/Kotlin servers, SourceKit-LSP | Optional `ozagia-lsp`, language-support and quality capabilities. Preserve manual/system install boundaries and explicit install/network approval. |
| Structured formats | `openapi-yaml`, `iac-yaml`, `iac-hcl`, `edit-yaml` | Shared YAML/HCL parser features and transaction-backed structural edit support. Missing parser refuses structural operations; no text-patch fallback. |
| Research formats and analysis | `research`, `pdf`, `ocr`, `office`, `media`, `data`; SymPy, Lark, pypdf, pdfplumber, reportlab, OCR, Office, media and pandas libraries | `ozagia-research` feature set. Keep external executables, native codecs, model downloads and optional formats explicit. PyMuPDF appears used but undeclared in `pdf` extra. |
| Security and outcomes | `keyring`, `outcomes-host`, `outcomes-signing`, `site`, `aws`, `aws-moto` | `ozagia-security`, `ozagia-outcomes`, and optional provider features. Cryptographic verification must fail closed; emulator/test dependencies need a support-packaging decision. |
| Recipe and evaluation | `image`, `eval-ifeval`; Pillow, benchmark and verifier dependencies | `ozagia-recipe/image` and support-only `ozagia-eval` features. Preserve explicit live/network opt-ins. |
| Convenience sets | `all`, `dev` | `all` is not the union of every extra; map it to a documented Rust convenience profile. Dev dependencies remain build-time only. |
| SCIP | Optional `protobuf`/`scip_pb2` imports without a declared extra | Define `ozagia-index/scip-protobuf` or another explicit packaging contract; current code refuses unknown binary wire format. |

Other system tools include Git, `jq`, `ripgrep`, `pass`, 1Password CLI,
Poppler/Tesseract/OCRmyPDF, Pandoc, Lean, Podman and SSH. The source-level
mapping and current missing-capability behavior are detailed in the parallel
packaging audit; `core/toolchain.py` still needs reconciliation against a Rust
tool catalog.

## Distribution and rollback findings

- Hatchling packages `src/ozagia`; the manifest declares 41 console scripts.
  The current metadata does not clearly exclude support modules.
- Runtime data includes web assets, OpenCode JavaScript, TOML task/process
  specs, JSON profiles and research data. Wheel/sdist inclusion of every
  non-Python asset is not proven by the current configuration.
- Release bundles target Linux x64, Linux arm64, macOS x64 and macOS arm64.
  The self-contained installer rejects Windows, Alpine/musl and other
  unlisted targets. Supported platforms for direct wheel use remain unclear.
- Installer rollback uses a retained release artifact and reinstall path;
  older local directories are deleted after startup. Rust binary target builds,
  installer parity, data inclusion and interrupted-upgrade recovery still need
  acceptance and drills.
- No Rust packaging manifest or complete target matrix exists in this checkout.
  Python remains the current release implementation until subsystem parity,
  security, packaging and rollback evidence passes.

The [runtime asset inventory](runtime-assets.tsv) enumerates 114 non-Python
files under `src/ozagia`: 84 terminal art frames, 15 task specs, five console
web files, three OpenCode plugin scripts, two tree-sitter queries, two
research JSON catalogs, and one each for process specs, model profiles, and
the default session workflow. They are present in the source package tree;
wheel and sdist inclusion is unverified. In this dirty checkout, the console
index references the new hashed CSS/JS pair while those files are untracked
and the prior tracked pair is deleted. Preserve this user work and validate
asset pairing from the produced distribution before release.

## D1 gaps

The feature mapping is source-level. Confirm transitive consumers and
missing-capability behavior at runtime; audit all entries in the external-tool
registry; establish direct-wheel platform support; verify wheel and sdist
contents for every runtime asset; and define Rust target, feature, update and
rollback policy. This audit did not run builds or tests.

See the [format and adapter matrix](format-adapter-matrix.md) for concrete
edit/index parser behavior and dynamic Python extension boundaries that must
also map to Rust packaging features or a compatibility layer.
