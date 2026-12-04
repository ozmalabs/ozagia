# Stage 3 v5 replay-pin and artifact-read hardening

**2026-12-04 · Offline evidence only.** V5 remains unregistered and live
dispatch remains disabled. No model call or primary-journal write occurred.

## Changes

- V5 preregistration now freezes the exact Phase 1 canonical-envelope and
  transport-body SHA-256 values for both cases. Registration validation checks
  those pins against the reviewed prompts when they are available. Historical
  replay retains the pins and checks every Phase 1 attempt-start record
  against them, while preserving the existing inspect-only prompt-drift
  closure path.
- V5 Phase 2 runtime-binding documents now include the exact canonical-envelope
  and transport-body hashes for each arm. Atomic runtime-binding commit records
  both pairs in canonical evidence; replay validates their shape and digest
  format and requires each Phase 2 start to match the pin for its condition.
- V5 artifact reads are capped at 1 MiB for registration loads, Phase 1 output,
  review/report, runtime binding, rejection closure, packet answers, and scoring
  inputs. Scorer archives are capped at 4 MiB and each uncompressed entry at
  1 MiB; entry metadata is checked before ZIP members are read. Registration
  and runtime-binding persistence now verify existing content-addressed files
  with no-follow regular-file reads capped at the expected byte length. The
  runtime-binding commit rereads its registration only through the bounded
  no-follow helper. Packet manifests are capped at 1 MiB and packet archives at
  4 MiB before persistence; existing artifacts use bounded no-follow reads.
  The registration CLI caps JSON input at 1 MiB. Generated scorer ZIPs are
  read through a binary-safe no-follow 4 MiB cap. External score inputs use
  no-follow regular-file reads capped at 1 MiB; score bytes captured by that
  bounded read are reused through commit without reopening the input path.
- V5 prompt-drift/closure checks cap changed mutable prompt reads at 1 MiB.
  Checked-in v5 package assets are separately hash-pinned by the reviewed
  manifest; the largest current asset is 13,740 bytes. V5 package validation,
  execution, review/rubric, score/packet, runtime-binding, return-card, and
  procedure callsites now use one no-follow regular-file reader capped at
  64 KiB. V4 package reads retain their prior behavior. Transport-failure
  transcript and summary reads are capped at 1 MiB and skip symlinked or
  oversized logs. The `preview-v5-request` continuation and
  `prepare-v5-registration` work-roles inputs are also bounded no-follow reads
  capped at 1 MiB. V4 paths retain their prior read behavior.
- Remaining v5 canonical artifact reads now apply the 1 MiB limit: Phase 1
  review record and Phase 2 runtime-binding reads in the resumption controller,
  plus registration, task-fit report, preclaim, skip, and predecessor runtime
  binding reads in the store. Historical v4 reads remain unbounded. The v5
  six-call offline lifecycle regression now asserts every canonical artifact
  read through these helpers supplies a bound.
- Updated the v5 runtime-binding schema and static package manifest pin. This
  is a pre-registration package revision; no existing v5 registration depends
  on the previous pin. V4 package/replay pins remain unchanged.

## Verification

- Focused history: the three-file run first reported **173 passed, 1 failed** in 188.79s. The failure exposed an accidental v5 cap in a v4 verifier; that V4 behavior was restored. After the final read-boundary edits, **12 targeted Stage 3 regressions passed in 2.78s**, covering symlink/oversize package inputs, caller/log bounds, registration and runtime-binding caps, and the v5 six-call lifecycle. The final repository-wide run passed **8,342 tests** (40 skipped), which includes the complete test tree. Model transport was intercepted in test harnesses; no live model was contacted.
- `.venv/bin/ruff check src tests` — passed.
- `.venv/bin/python scripts/docs/generate_docs.py --check` — 47 pages up to date.
- `git diff --check` — clean.
- Final full-tree verification is recorded in the [repository verification report](intent_to_outcomes_repository_verification_2026-12-04.md): **8,342 passed, 40 skipped, 6 warnings**; target-enabled SSH executor suite: **20 passed**.

The suite confirms offline lifecycle invariants. It does not authorize live v5
registration or dispatch, nor establish a Stage 3 outcome.

| Artifact | SHA-256 |
| --- | --- |
| `src/ozagia/core/outcomes/study_protocol_v4.py` | `b61dde0d5d6ce52851bb3cfe31e4be239d56ceecf72b1d7a6e79515dd2d7d2b5` |
| `src/ozagia/core/outcomes/state.py` | `7a7f01cc747be38753b92bee0fb7717ab6cb96366dc54fcf288df564029abb21` |
| `src/ozagia/core/outcomes/store.py` | `f2fe20a0180015dc24c852a3e047760b048b26eb6dfbed512e94acfbbbcfca26` |
| `src/ozagia/eval/resumption.py` | `8d61dbb90f513dc239f8127a327be5a5202080db3f62178adcdf13337950cb73` |
| `docs/results/intent_to_outcomes_stage3_v5/phase2-runtime-binding.schema.json` | `a7d782392684b62d61e49abfe4ddfb7a579e1a054066df145c24532601c1f546` |
| `docs/results/intent_to_outcomes_stage3_v5/SHA256SUMS.txt` | `ba0d7f3bfb1422a91372b7098ad5af1bbb4a5d4bbbcbd0bd9c5c977221ae6b9c` |
| `tests/test_eval_resumption.py` | `be43584c3fae31d16a8cccb18665cc01eefab637aa6ccd7d7ebf6040b5c0650a` |
| `tests/test_outcomes.py` | `6041907bc68b232c7a6b86002984a6a255ead42936a8babef3d7f05d4383ec81` |
