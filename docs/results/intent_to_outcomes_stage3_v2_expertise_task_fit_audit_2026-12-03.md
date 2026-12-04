# Stage 3 v2 expertise task-fit audit — 2026-12-03

Reviewer: independent agent `/root/agent_acceptance_audit`. This is an agent
assessment, not human approval. The two exact inactive definitions reviewed
were:

| Arm intent | Definition evidence | Intent revision | Expertise content SHA-256 |
| --- | --- | --- | --- |
| `stage3-mit-angular-expertise-20261203` | `or-00000054-dd425b9157ca` | `4d365a3a…dfc33c` | `c2bdf1a1e5d87803f9c736228d298de91cec1445e4658dc4e8ad5876d6c06c6d` |
| `stage3-mit-cart-expertise-20261203` | `or-00000061-dff14643550f` | `863267f5…73ca0c` | `c2bdf1a1e5d87803f9c736228d298de91cec1445e4658dc4e8ad5876d6c06c6d` |

The definitions are byte-identical, version 2 of `resume-canonical-state`,
with `applicability.requires_expertise=[]`; both remain inactive.

## Agent verdict: not fit for this paired treatment

The v2 content is conservative and preserves the intended boundaries: it
requires recorded decisions for approvals, exact project/scope, current
revision, canonical evidence and verified outcomes, and it stops on missing or
uncertain state. Those are sound instructions for an Ozagia-managed workflow
where the worker can inspect that state.

The preregistered Phase 2 driver is a tools-off stateless text session. It
passes the frozen Phase 2 prompt, the reviewed Phase 1 continuation, and (in
the treatment arm only) the expertise bytes. It does not expose a canonical
intent summary, return-to-work projection, project link, gates, evidence
records, or journal tools. The v2 procedure tells the worker to inspect these
records and record attempts/evidence in the journal. Those steps cannot be
performed in this session and are mostly irrelevant to the angular and
cart-pendulum calculations. Activating v2 would therefore confound the
treatment and could invite unsupported claims that the worker inspected or
updated Ozagia state.

The agent recommends keeping both v2 definitions inactive for this study. A
replacement treatment should either provide an explicitly bounded read-only
projection to both arms and use task-fit expertise instructions that never
claim journal access, or choose a different task with the required canonical
workflow interface. Any replacement needs a new content digest, independent
review, and revised canonical preregistration before Phase 2 dispatch.

No definition was changed or activated, no approval was recorded, and no Phase
2 call was made during this audit.
