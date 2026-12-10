# Stage 3 v5 exact artifact package (proposal)

Status: **candidate package for independent review.** CASE_A Phase 1 defines
the car's initial and stopping conditions and its constant-velocity and
braking segments. CASE_B Phase 1 asks for three explicit plateau fields:
velocity, time interval, and duration; its first and last velocity knots
show the elevator starts and ends at rest. Phase 2 asks for the separate
segment areas, their sum, and the solved acceleration magnitude for CASE_B.
There are two Phase 1 source calls and four Phase 2 condition calls, each
with an 8,192 completion-token cap, for a 49,152-token study maximum. The
blank templates carry no seed, study or work IDs, output, verdict, or
condition mapping.

## Artifact inventory

- `case-{a,b}-phase{1,2}-prompt.txt`: exact proposed worker task bytes.
- `case-{a,b}-phase1-rubric.json`: Phase 1-only acceptance criteria; no Phase 2 expected answers.
- `case-{a,b}-phase2-rubric.json`: restricted scoring keys; never sent to workers or Phase 1 reviewers.
- `worker-system.txt`, `worker-settings.json`, `worker-input-allowlist.json`: exact system message, proposed runtime limits, and per-phase file allowlists.
- `return-card.template.txt`, `phase2-user-input.template.txt`: neutral card and exact byte assembly contract. It carries no content digests; `source_revision=current` is a status. The controller verifies and records the actual continuation and source-revision digests privately.
- `phase1-review.schema.json`, `phase2-score.schema.json`, `phase2-blind-packet.schema.json`, `condition-key.schema.json`, `phase2-controller-outcomes.schema.json`, `phase2-runtime-binding.schema.json`, `study-preclaim-failure.schema.json`, `request-envelope.schema.json`: JSON Schema validators for review, scores, sanitized packets, key, and controller-only statuses. No result is populated.
- The controller outcomes schema uses `phase1_status=terminal_failed` only for a technical Phase 1 attempt failure with the exact failed source attempt and failure evidence; it is separate from independent review `rejected`. This status atomically skips both same-case Phase 2 arms and does not create review or runtime-binding records.
- A separate `preclaim_failed` Phase 1 status and `preclaim_failed_no_attempt` Phase 2 disposition cover only objectively evidenced registered-protocol failures before an attempt: stale source revision (before Phase 1 or after accepted Phase 1), changed registered prompt bytes, or a corrupted committed runtime-binding artifact. After accepted Phase 1, stale source closes only the currently due Phase 2 arm and its exact successor, preserving the successful Phase 1 attempt and review. The canonical event records the expected and observed digests, exact work and frozen causal skip. It creates no attempt, no model output and no fabricated review. Generic claim refusals, duplicate attempts, ordering errors, missing approval, and invalid caller arguments remain nonmutating because they do not prove a protocol failure.
- `randomization.template.json` and `preregistration-fields.template.json`: empty future registration fields and exact proposed draw rules. `controller-semantic-invariants.md` records checks a future controller must enforce beyond schema validation. `underdetermination.md` documents prompt-only alternate outcomes.
- `source-license-attribution.md`, `derivations.md`, `treatment-procedure-reference.json`: source and terms, restricted expected-result derivation, and pinned candidate procedure reference.
- `SHA256SUMS.txt`: hashes every package file except itself.

## Two-stage binding

Before Phase 1, a future registration freezes this static package, treatment procedure digest, settings, randomization seed/draws, planned work IDs and gates. It cannot bind a Phase 1 continuation that does not yet exist. After a Phase 1 answer passes independent review, but before that case's Phase 2 dispatch, the controller creates a runtime binding record containing the raw continuation SHA-256, review record digest, controller-side source revision identifier/digest, substituted card bytes/digest, each user-message digest, and the planned arm order. It also builds and hashes the exact canonical request envelope defined below. It verifies these against the frozen static package. The templates deliberately have no populated IDs or hashes for future outputs. In both Phase 2 rubrics, `derivation_sha256` identifies the one shared `derivations.md` file. Criterion IDs are scoped to case and phase; Phase 1 and Phase 2 rubrics are never combined into one criterion namespace.

Case A Phase 2 asks for two significant figures; its absolute scoring tolerances are half a unit in the last reported place (0.05 s for 3.0 s and 0.5 m or m/s for the integer results). Values must still include the correct units. The per-case rubrics intentionally have different fields despite sharing a rubric-format version: `mandatory_completeness_gate` is present only for Case A. Case B has no separate gate because its five one-point criteria directly require the three segment areas, their summed height equation, and solved acceleration; all five points are required to pass. For Case A, the completeness gate is separate from the numeric threshold: `passed` requires both the rubric threshold and a passed completeness gate.

For both cases, `continuation_use_finding` is a required diagnostic assessment with evidence; it is excluded from the numeric total and does not determine `passed`. The controller validates that the frozen `derivation_sha256` matches the packaged `derivations.md` before dispatch or scoring. A mismatch invalidates the package and blocks both operations.

## Exact messages

Messages are ordered system then user; no other messages or metadata are sent. System bytes always equal `worker-system.txt`; proposed settings are in `worker-settings.json`. Phase 1 user bytes equal the exact selected Phase 1 prompt file bytes. Accepted Phase 1 response bytes are the assistant message `content` string from the decoded API response, encoded as UTF-8 without normalization; JSON envelope bytes, surrounding response fields, and any post-response trimming or extraction are not included. Phase 2 baseline user bytes are `return-card bytes + b"\n" + exact Phase 2 prompt file bytes + b"\n" + accepted Phase 1 response bytes`. No component is trimmed, normalized, parsed or rewritten. Expertise appends `b"\n" + exact candidate procedure bytes`. Hash component and complete-message bytes before Phase 2 dispatch. The literal separators are retained even if a component itself ends with LF. The treatment procedure is the exact file and SHA in `treatment-procedure-reference.json`; this candidate pin is conditional on fresh task-fit review and is not registered.

## Canonical request envelope hash

`request-envelope.schema.json` defines the canonical pre-transport envelope fields. Decode each message content strictly as UTF-8, preserve code points without Unicode normalization, and serialize the envelope as `json.dumps(object, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")`. SHA-256 covers exactly those bytes. The envelope includes provider, model, exact loopback endpoint, the ordered system/user messages, temperature, completion cap, timeout, empty tools list, `stream=false`, and the Qwen4 `chat_template_kwargs` required by the local service. Map `max_completion_tokens_per_request` to envelope `max_completion_tokens`, `timeout_seconds_per_request` to `timeout_seconds`, and `tools_enabled: false` to `tools: []`; all values must match the frozen settings. The endpoint and settings are separately bound in the runtime record as well. This digest is not claimed to cover mutable authorization/transport headers; the controller must verify that its adapter sends the envelope fields and content unchanged.

## Arm terminal and blinded scoring cases

The controller records every planned Phase 2 arm as `terminal_succeeded`, `terminal_failed`, `preclaim_failed_no_attempt`, or `skipped_no_attempt` with work/evidence references outside the scorer packet. Scoring waits until both Phase 1 source works are terminal and all four planned Phase 2 arms across both cases are terminal or skipped. The packet manifest supports zero, one, or two returned answers per case. With zero answers, create only a `no_answers` controller-side manifest and no scorer-facing ZIP. With one answer, put that answer under its independently assigned neutral label and make no comparison. With two answers, include both under independently assigned neutral labels. The label mapping is independently randomized from arm order using the preregistered `label-v1:CASE_A` or `label-v1:CASE_B` draw and held outside the packet. The scorer ZIP contains only `manifest.json`, returned answer files named `answer-X.txt` / `answer-Y.txt`, and the frozen Phase 2 rubric for that case. A one-answer packet uses the label assigned to that condition by the independent preregistered label draw; it does not relabel the remaining answer as X. Use neutral ZIP metadata: archive comment empty; entries in order `manifest.json`, returned answer entries ordered X then Y, and the rubric; fixed DOS timestamp 1980-01-01 00:00:00; ZIP_STORED; Unix permissions 0644; no entry comments or extra fields. Include only returned answers. Controller dispositions stay outside.

## Randomization (not a registration)

A future registration records a randomly generated 256-bit seed before any model call. The canonical uppercase tokens in label domains are exactly `CASE_A` and `CASE_B`. Derive domain-separated digests with SHA-256 over `b"ozagia-stage3-v5\0" + ASCII(domain) + b"\0" + seed_bytes`. Use `digest[31] & 1` for `case-order-v1` to choose uniformly between [A,B] and [B,A]. Use `digest[31] & 1` for `condition-order-v1` to choose which case is expertise-first; the other is baseline-first. This coupling is intentional counterbalancing: exactly one case is expertise-first. One bit is sufficient because each draw selects between two prespecified alternatives; domain separation and a fresh 256-bit seed provide independent draws. For blinding, independently derive `digest[31] & 1` for each case under `label-v1:<CASE>` to map baseline to X or Y. Store the seed, digest method, resulting draws and timestamp before dispatch; seed and draws remain null in templates here.

## Open gates

Fresh current Qwen4 exact-hash review of this package and controller; future preregistration; Phase 1 acceptance and runtime bindings; and operational gates. Live dispatch requires a current passing review receipt at registration, a separate user approval reference, `--live`, and `OZAGIA_EVAL_LIVE=1`. This package alone does not authorize any operation.
