# Stage 7 signed telemetry envelope review

**2026-12-04 · Keep the publisher disabled.** The shared signature and delivery format passed offline interoperability checks. The current recipient enforces the signed estimator data and validity window. Public operation still needs the organization release and withdrawal policy. [Envelope contract](../contracts/telemetry_signed_aggregate_v1.md) · [Policy proposal](intent_to_outcomes_stage7_privacy_policy_proposal_2026-12-04.md)

## Findings that affect readiness

1. **The signed estimator boundary was corrected.** Initially, the recipient verified the envelope but read aggregate buckets and expiry from separate cached values. The current code verifies those cached fields against the canonical artifact, derives the estimator values from it, and checks `created <= now < expires` at release. New tests cover inconsistent cached fields and time checks after approval. [Recipient](../../src/ozagia/core/outcomes/telemetry_baseline.py)
2. **Bound persisted comparison reads.** The updated envelope and download configuration readers open files in nonblocking mode and check the descriptor's file type. New tests cover named pipes. The persisted comparison reader still calls `read_bytes()` before enforcing its byte limit, and the gate status path reads the same validation target through the general file hash helper. Use bounded regular-file validation when reading or reusing a comparison and when checking its gate evidence. [Recipient](../../src/ozagia/core/outcomes/telemetry_baseline.py) · [Download config](../../src/ozagia/integrations/outcomes/telemetry_baseline_config.py) · [Gate status](../../src/ozagia/core/outcomes/gates.py)
3. **Define publication boundaries before public use.** The Worker verifies a pinned Ed25519 envelope on POST and GET. Public GET visibility ends at signed expiry or server withdrawal. The updated contract states that withdrawal keeps the database cooldown and previously saved offline envelopes remain locally verifiable until their signed expiry. Carry that limit into the approved participation terms. Distinguish signed expiry from cooldown expiry in POST receipts, since list entries currently use `expires_at_ms` for signed expiry and POST uses the same field name for database expiry. The Worker also accepts JSON duplicate member names through `JSON.parse`, while Python rejects them. Signed values are verified after normalization and emitted canonically. Align or explicitly document the input policy, and test declared and streamed size limits.
4. **Do not use the bucket cooldown as a privacy authorization.** The Worker recognizes coarse fields, suppresses repeated releases for one exact bucket, and exposes a public list limited to 100 entries. It does not establish consent, a minimum count of distinct authenticated members, or overlap protection across journals, cohorts and periods. A syntactic example is leading-zero model majors. `4.x` and `04.x` both pass validation and derive different cooldown buckets even when they name the same numeric release. Define one canonical model-version namespace and preserve compatibility for historical offline signatures. Keep the organization coordinator and applicable privacy checks in front of publication. The repository Worker config has no cohort database, publisher token or public-key binding. A default-branch push triggers deployment according to the companion repository documentation. [Cross-journal audit](intent_to_outcomes_stage7_cross_journal_boundary_2026-12-03.md)

## Offline verification

- Python telemetry, recipient CLI, config, membership, and queue tests passed 67 of 67 after the recipient fixes. The producer and recipient agree on the exact fixture bytes, raw public-key fingerprint, signature domain separation, base64 padding and signed expiry. Unknown fields, tampered envelopes and unpinned keys are refused in the tests.
- Companion Worker tests passed 16 of 16 with fake D1 after scheduled cleanup gained a 100-row limit. An independent in-memory SQLite 3.53.1 check ran the actual migration and deletion SQL. It removed 201 due rows in batches of 100, 100 and 1, including tombstones, while retaining the live row. Signed expiry hides data immediately. The hourly cleanup job can take additional runs to physically delete a backlog.
- Both fixture copies match byte for byte. Scoped Python Ruff and both repository diff checks passed. No hosted Worker, live D1 or external publication was exercised.

## Reviewed hashes

| Artifact | SHA-256 |
| --- | --- |
| Contract | `06572201fbefca5f556943a9ce29470cb363af3397b76352cdb20b9c063f6819` |
| Python recipient | `2f9b86deb1b4bfb462058c429aba9effb7d43cd690cc4353463c7d3b10b4b7b0` |
| Python download config | `5ee132adcd622254c540e374a89a90816b7abae9837f1b18d67fee822348dd04` |
| Python recipient tests | `f81d306a4a28f57f474308bc1f913ba00a8be056ce6f03655c1a7c0498c517f7` |
| Python download config tests | `8dc44faa2eab91dc47d4c6c7280b53dfe6291e14e4af1b090f7f561fade22a10` |
| Shared fixture in both repositories | `625574d756d1360d0abbfebf5a7cbf8243b66ba4e9359570e0f7048ce5b00c91` |
| Worker cohort handler | `ad8fb24f0551e23c5c6f4e4161f5b6e63623fa771048c187a237a0b0d0acbe31` |
| Worker router | `4b378175365a6025b13a9910e59af5a1587f07ef846da3e47f215a5a0205452f` |
| Worker config | `6d5e959891a954264f5a4392b9adfa7fc88ed62b28ea2b574189d79cf0786385` |
| D1 migration | `115ebe36287392f99c787eec0852f7562b6e78342a014285f8080ea45897b9d7` |
| Worker cohort tests | `7be22a2e79f86f7ae252047b119dc96b016aece67c9d9fd199e284b80be461d7` |

## Current-source reconciliation (2026-12-05)

The earlier persisted-comparison read finding is resolved in the current
checkout. `_verify_comparison_manifest` reads the canonical comparison through
`_read_local_file`; that helper opens with `O_NOFOLLOW`/`O_NONBLOCK`, requires a
regular file, and enforces `MAX_ARTIFACT_BYTES` (64 KiB) both from file metadata
and while reading. Gate evidence revalidation resolves the recorded target and
uses `sha256_file`, which also opens without following symlinks, requires a
regular file, and has a fixed 8 MiB bound. This is a source inspection only;
the tests were not rerun for this reconciliation, and the earlier test results
remain attached to their recorded hashes.

Current source hashes:

| File | SHA-256 |
| --- | --- |
| `src/ozagia/core/outcomes/telemetry_baseline.py` | `5a8f9967396876cb6d7e0cec5943eee77e40de0d4be5f2e39a5d9cfed71dbcfe` |
| `src/ozagia/core/outcomes/gates.py` | `90764c306554e24b12df567c8e6be929b2dfbee905964c1f0e6b3943b9c70e35` |
| `src/ozagia/core/outcomes/effects.py` | `857d244059a3c2fee53ab574c5f139d89eeeed1257a7cefb7d0b7fe57432749b` |

This resolves that local file-boundary finding only. Organization release and
withdrawal policy, authenticated cohort membership across journals, hosted
publication/fetch, and deployment/retention evidence remain unverified; keep
the publisher disabled and Stage 7 open.
