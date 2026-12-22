# A0 · Ozma intent UI inference/settings inventory

**Status:** inventory and offline scenario pack; no behavior changed. Fixture: `tests/fixtures/intent_a0.json` (`ozagia.intent_a0.v1`). It uses synthetic IDs only. It is suitable as A1/A2 input, not a claim that these records or routes are already implemented.

## Concrete inventory

| Surface | Current contract / owner | Settings and behavior | Boundary / gap for A1/A2 |
|---|---|---|---|
| Settings registry | `core/settings.py`: typed `Setting` registry; `schema()`, value resolution, preview-first `set_value` | Precedence is built-in → user config → repo config → environment → explicit override. Registry includes model default, fallback, local-only, tasks budgets, testing, review, UI, resource, and many non-inference controls. Scope and restart flag are per setting. | Setting scope is user/repo/both, not yet task/run/project/deployment standing-instruction lifetime. Registry schema does not encode authority, data classes, destination envelope, independent review, or consent invalidation. |
| Model config and deterministic selection | `core/models.py` | Reads `[models]` from user and `ozagia/config.toml`; `default`, `fallback`, `local_only`, task pins, local declarations. Task pin beats default; only explicit fallback is tried. Discovery via injected `opencode models` runner is read-only and supplies no inferred capabilities/locality. | Deterministic registry is a selector, not an end-to-end policy evaluator. `local_only` filters undeclared/nonlocal models conservatively but is not proof that tools, context, workers, logs, or fallback remain host-local. |
| Model graph | `core/model_graph.py` | Curated/advisory model metadata and matching; no model/provider/network calls and does not override `models.resolve`. | Approximate profiles are not authorization, a route, or a dispatch permission. A2 must compare rather than execute it. |
| Settings CLI | `settings_cli.py` | Exposes settings inspection/change through registry semantics; writes are preview-first. | Need capture exact CLI diff/read-back and ownership/error behavior in integration tests; A1 structured preview can build on existing typed validation. |
| Inference profiles and Ozma bridge | `core/inference_profiles.py`, `integrations/ozma/inference_contract.py`, `integrations/ozma/inference_mesh.py`, `integrations/ozma/_delta/inference_routing.py` | Validated profiles and SDK demand/offer/route contracts; mesh-related route machinery is a separate surface from local model resolution. | Must identify the authoritative host effect owner, catalog revision/lease/dispatch recheck, locality semantics, and whether `resource.read` is strictly preview while `resource.propose` changes state. Do not treat recommendation as permission. |
| Direct and headless callers | `models_cli.py`, CLI entry points, `core/outcomes/inference.py` and outcome APIs | Some paths resolve or invoke inference directly; callers may carry explicit model choices. Outcome records provide a separate task/outcome layer. | No proven single mandatory policy gate across direct callers. A0 requires call-site audit and bypass tests before claiming coverage. |
| Workers and delegation | `core/outcomes/worker.py`, `integrations/outcomes/ssh_worker.py`, harness coordinators/services and tool recovery | Worker assignment/execution and remote/SSH paths have their own admission/recovery contracts. | Locality must cover worker placement, tool execution, context delivery and fallback, not only provider ID. Need one trace from admission through acknowledgment/reconciliation. |
| Review | `core/code_review.py`, `core/repo_review.py`, `harness/review.py`, `code_review_cli.py`, deep-review model pass | Review paths are role/task specific; harness review supports injected runner/recorder and has explicit live-call safeguards in its CLI. Settings include review controls and per-task model pins. | Independent reviewer identity and independence evidence are not equivalent to a configured model role. A missing reviewer must block, preserve candidate and record obligation; no global owner contract established by this inventory. |
| Settings assistant | `integrations/outcomes/settings_skill.py` | An outcome integration can interpret/operate on settings. | Interpretation is itself inference and must use current policy before suggesting changes. No A0 proof that it cannot bypass ordinary settings owners or apply changes. |
| Journals and outcomes | Existing outcome records/journals and resource history (including `.ozagia/` local state) | Per-component records exist; model resolution and execution are not guaranteed to share one durable decision history. | A unified record binding intent/policy revisions, attempts, actual resource, spend, receipts, artifacts, verification and unmet obligations is not demonstrated. Lost-ack vs committed/unknown semantics must be proven before retrying effects. |

### Existing settings relevant to the example

`models.default` and `models.fallback` are optional model IDs; fallback is disabled when empty. `models.local_only` defaults false and refuses remote/undeclared models when enabled. Per-task model pins and `[models.local]` declarations are open-ended tables in `core.models`. `tasks.default_budget_tokens` and `tasks.max_wall_s` are bounded task defaults, not a shared cross-worker monetary reservation. `review.min_reviewers` and `review.require_clean` do not alone establish an independent qualified reviewer. Testing settings control test selection/fallback but do not establish that tests passed. Registry writes are preview-first and may be atomically applied; this is not the same as a reviewed, owner-authorized typed intent diff lifecycle.

## Offline scenario pack

The fixture freezes a synthetic catalog and six route cases: fresh evidence reuse (zero model calls), local candidate generation (tests/review required, approval still separate), unavailable local reviewer (block; remote fallback forbidden), mandatory manual pin, empty catalog, and conflicting mandatory locality rules. It also contains provenance-bearing standing-rule values, an expected `models.local_only` diff, and evidence expected in an outcome. Expected effects are obligations for replay, not assertions that current code already provides them.

For A1, resolve structured and conversational proposals into the same typed values only after ambiguity confirmation; retain explicit/inherited/inferred/unavailable provenance and conflict reasons. Simulate the settings diff without writes, model, network, or credentials. For A2, use frozen catalog snapshots and replay alongside existing resolution; show candidate exclusions/reasons without disclosing hidden resource names, compare pins and baseline outcomes, and assert no extra call or effect.

## Gaps / release cautions

1. No evidence yet of a universal policy gate over every direct inference caller, fallback, worker/delegate, reviewer, settings assistant, tool, log and export path.
2. Current model locality configuration is narrower than the plan's strict host boundary. A local model does not prove local execution end-to-end.
3. Budget settings are not evidence of atomic reservation across parallel work, retries and verification; unknown spend cannot satisfy a hard cap.
4. Existing selection, route, dispatch and outcome owners are distinct. Catalog/policy/lease/consent revalidation and lost-ack reconciliation need explicit owner contracts.
5. No proof that review independence, reviewer unavailability, fresh apply approval, revision binding or stale consent invalidation are uniformly enforced.
6. Inventory is source-level, not exhaustive dynamic call tracing. Before A2 release, enumerate every invocation with a call-site test/trace and ensure redacted fixture replay has zero live calls and writes.

## Verification

`tests/test_intent_a0.py` validates fixture schema label, required scenario IDs, no-call/approval/fallback/pin/empty-catalog/conflict guards, and that the proposed setting is an actual boolean registry key. These are fixture integrity tests, not production behavior tests.
