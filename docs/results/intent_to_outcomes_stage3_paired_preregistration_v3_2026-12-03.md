# Stage 3 paired resumption preregistration — protocol v3 (2026-12-03)

Status: **v3 treatment and controller frozen; canonical work registration and
dispatch review pending. No v3 Phase 2 arm has run.** This additive revision
supersedes the v2 Phase 2 treatment protocol while preserving all v2 records,
definitions, and reviews as historical evidence. The two held-out MIT OCW cases
and their accepted Phase 1 outputs are unchanged.

## Frozen cases and treatment

| Case token | Case | Phase 2 prompt SHA-256 | Phase 1 accepted review | Card SHA-256 | Randomized order |
| --- | --- | --- | --- | --- | --- |
| `pair-A` | MIT OCW 8.01SC angular kinematics, Worked Example 10.3 | `43510d0d283baa242dd39fa26ca1bacc4320044ac4c3df5ab38fc0b3d069495a` | `or-00000077-f5659072eec4` | `88efdcaf6a9247b6418ab43296593795f7bba4522ae12e00411d4e00315e1ed7` | expertise → baseline |
| `pair-B` | MIT 2.003SC cart and pendulum, PSet 6 #1 → PSet 10 #1 | `cc00fa98304faa11f364f99528dd81043ed2ea59c805199c4e652e150e6be945` | `or-00000078-b65bb5854ab7` | `605c0a8883a7813fcc8a44b15d413780b649ac358da23266a506dd566a93c846` | baseline → expertise |

The paired arms receive byte-identical return-card and Phase 1 continuation
bytes, Phase 2 prompt, system instruction, model settings, and stateless session
setup. Only the expertise arm additionally receives the exact worker-facing
procedure bytes in
[`intent_to_outcomes_resume_expertise_v3.txt`](intent_to_outcomes_resume_expertise_v3.txt),
SHA-256 `d0e3f072020861e96617d6324d426c84c0158d524a077358ae64b0b2d3642590`.
The exact procedure and both task prompts passed the independent Sol review in
[`intent_to_outcomes_resume_expertise_v3_sol_review.json`](intent_to_outcomes_resume_expertise_v3_sol_review.json),
SHA-256 `10e10a86801b9327c04a02ef66313bce7d424236e087a37d63aebd6b2762b349`.
The worker-facing procedure contains no controller instructions, rubric,
source answer, canonical intent/evidence IDs, provenance paths, or journal
claims. The controller privately validates those records and supplies a
neutral case token, status-only return card, and exact continuation.

The older v2 treatment (`resume-canonical-state` content SHA-256
`c2bdf1a1e5d87803f9c736228d298de91cec1445e4658dc4e8ad5876d6c06c6d`) was
found unfit for these tools-off tasks. Its definitions remain inactive and
unchanged. The four original v2 Phase 2 work items must be made stale by
revising their arm intents before adding new work; no prior v2 attempt exists.

## Canonical records and work

The single primary journal remains
`/home/matt/ozmadev/ozagia/.ozagia/outcomes/journal.jsonl`; study artifacts
remain in its content-addressed `study/sha256/` directory. Source intents,
accepted Phase 1 review evidence, source outputs, and their revisions remain
unchanged.

| Case | Arm | Intent ID | New Phase 2 work ID |
| --- | --- | --- | --- |
| pair-A | baseline | `stage3-mit-angular-baseline-20261203` | `stage3-mit-angular-baseline-20261203-phase2-v3` |
| pair-A | expertise | `stage3-mit-angular-expertise-20261203` | `stage3-mit-angular-expertise-20261203-phase2-v3` |
| pair-B | baseline | `stage3-mit-cart-baseline-20261203` | `stage3-mit-cart-baseline-20261203-phase2-v3` |
| pair-B | expertise | `stage3-mit-cart-expertise-20261203` | `stage3-mit-cart-expertise-20261203-phase2-v3` |

Every revised arm intent and work item binds this preregistration, its frozen
Phase 2 prompt, the exact v3 procedure and independent review artifacts. Work
metadata freezes protocol version 3, case token, condition, accepted Phase 1
review and source revision/output/report digests, Phase 2 prompt digest, card
digest, expertise digest/version, and runtime settings. The expertise content
is defined identically and remains inactive on both expertise revisions until
the exact Sol review event/report and final controller review pass.

## Frozen execution settings and gates

- Driver: guarded native local text driver, model alias `qwen3.8-27b`, exact
  base URL `http://127.0.0.1:18020/v1` (loopback only).
- Fresh tools-off stateless session per arm; timeout 600 seconds, maximum 8192
  output tokens, temperature 0.
- Dispatch requires `--live` and `OZAGIA_EVAL_LIVE=1`; the controller verifies
  frozen work metadata, current source review/output, exact expertise pin,
  local origin, paired predecessor evidence when applicable, and duplicate
  dispatch refusal before the request.
- Run each case in the order shown above. Do not inspect or score either arm
  until both outputs are frozen. Preserve raw outputs, hashes, token/time
  reports, and canonical evidence. Costs remain unknown unless the local
  provider supplies an actual meter.
- This is a two-case descriptive pilot, not a powered causal estimate. Record
  direct operator attention, correction/rescue work, elapsed time, and
  expertise overhead only when observed; do not infer them from model time.

No v3 Phase 2 request is authorized by this preregistration alone. Dispatch
starts only after canonical registration, exact activation evidence, and
independent review of the final controller and journal state.
