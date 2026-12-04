# Stages 6 and 7 exit evidence audit

2026-12-04. Both stages remain open. The plan defines the exits at [Stage 6 and Stage 7](../plans/2026-11-27_intent_to_outcomes_delivery.md#6-provision-capacity-on-premises-and-in-the-cloud).

| Stage and criterion | Verified evidence and remaining work |
| --- | --- |
| 6 · Provision, inspect, drain and release a managed resource | The rootless Podman adapter and its recorded opt-in run verify this for a disposable container from a cached image. A read-only check on December 4 confirmed the tested image remains cached and no container with the disposable provider label remains. [Adapter](../../src/ozagia/integrations/outcomes/podman_local.py) · [Lifecycle test](../../tests/test_outcomes_podman_local.py) |
| 6 · Reconcile ambiguous create without a duplicate or premature reservation release | The local adapter adopts the same named, inspected container after loss of its create receipt. The generic decision function covers incomplete and empty lookup, conflicts and explicit release evidence. A cost reservation tied to a real cloud provider operation and a provider-backed lost-response exercise remain missing. [Capacity contract](../../src/ozagia/core/outcomes/capacity.py) · [Quota implementation](../../src/ozagia/core/outcomes/quota.py) |
| 6 · Return shared capacity and preserve the enrolled host | The local slot test proves reuse and preserves a separate enrolled-host claim. The Podman lifecycle verifies disposable teardown and preservation of the separate local claim. Provider evidence is still needed for native pool return and actual enrolled-host preservation. [Slot test](../../tests/test_outcomes_capacity.py) · [Provider readiness audit](intent_to_outcomes_stage6_provider_readiness_audit_2026-12-03.md) |
| 6 · Complete the cloud pilot under a hard cap | No eligible account/service, documented credit coverage, authorized spend ceiling, or approved create and teardown identity is recorded. Kiro identifies a local AWS identity lead. The OpenCode Go cap covers model work. The pilot still needs separately authorized provisioning and dispatch, one bounded workload, startup and idle measurements, confirmed release, and provider credit or billing evidence. [CAP-1 specification](../intent_to_outcomes_spec.md#worker-capacity-and-provisioning) · [Provider readiness audit](intent_to_outcomes_stage6_provider_readiness_audit_2026-12-03.md) |
| 7 · Keep workflows and estimates available offline | Canonical local workflow and forecasting paths use the local journal. Aggregate comparison and estimator input have generated-key offline conformance. Local workflow and estimation remain available without telemetry. [Forecast](../../src/ozagia/core/outcomes/forecast.py) · [Offline estimator input integration](../../tests/test_outcomes_cli_telemetry_baseline.py) |
| 7 · Stop uploads on opt-out, purge the queue and verify retention | Local tests cover default denial, opt-out, clearing and expiry. The disabled Worker fixture covers publisher withdrawal and expiry. Actual receiver retention, user opt-out stopping transmission, and any deletion obligations still need an approved policy and end-to-end evidence. [Local queue tests](../../tests/test_outcomes_telemetry_queue.py) · [Privacy policy proposal](intent_to_outcomes_stage7_privacy_policy_proposal_2026-12-04.md) |
| 7 · Publish authenticated cohorts under disclosure rules | The local aggregate allowlist, minimum cohort, signed roster and distinct-member checks are implemented and covered by generated-key tests. The same-journal overlap guard covers roster aliasing and replay. The companion Worker has a disabled publication API with bucket allowlisting and publisher-token checks. Organization-controlled trust, member consent, cross-journal overlap enforcement, and approved disclosure remain unverified. [Local membership tests](../../tests/test_outcomes_telemetry_membership.py) · [Cross-journal boundary](intent_to_outcomes_stage7_cross_journal_boundary_2026-12-03.md) |
| 7 · Configure aggregate downloads independently and compare with local evidence before use | Local and organization download settings, pinned publisher signature, cohort comparison, exact operator gate, and conservative estimator-input release are tested offline. The disabled Worker and local importer now agree on signed delivery bytes. A trusted remote retrieval and real comparison still need the organization path. [Wire contract](../contracts/telemetry_signed_aggregate_v1.md) · [Recipient verifier](../../src/ozagia/core/outcomes/telemetry_baseline.py) · [Recipient test](../../tests/test_outcomes_telemetry_baseline.py) |
| 7 · Evaluate, activate and revoke a fetched expertise version and preserve historical pins | Signed loopback fetch, inactive import, applicability checks, activation, historical pin replay and revocation are verified. The separate held-out scorer accepts caller-supplied inputs. A run tied to the fetched edition and evidence against a trusted organizational publication remain open. [Fetch lifecycle](../../tests/test_outcomes_expertise_fetch.py) · [Held-out scorer](../../src/ozagia/core/outcomes/expertise_eval.py) |

The remaining Stage 6 implementation can begin with a provider-neutral test contract in a disposable journal. Bind an operation key and a hard capacity reservation before dispatch, hold exposure while create or teardown is uncertain, and release or settle only from provider lifecycle and usage evidence. Existing quota admission is work-scoped, so any integration must preserve its current safeguards and verify the provider effect explicitly.

Stage 7 can bind the local held-out evaluation path to an exact fetched package and canonical evidence. Release remains contingent on the organization naming a policy owner, publisher and coordinator, providing the pinned key lifecycle and applicable membership/participation terms, approving disclosure and retention rules, and authorizing a deployment. The known organization contact is Matthew Parslow (`matt@ozmalabs.com`).

## Signed aggregate interoperability evidence

The companion Worker now verifies the recipient's existing signed envelope before accepting or returning it. Its individual GET emits the exact canonical bytes. Test fixtures cover missing pins, tampered signatures and artifacts, unsigned input or stored data, disclosure fields, expiry and withdrawal. The recipient also enforces the coarsened model version and safe timestamp range. An existing gate rejects a copied aggregate object with altered bucket or timestamp fields. The estimator uses the values in the reverified signed artifact. Readers refuse FIFOs supplied as the aggregate, configuration, or either pinned key without waiting for a writer. This connects the format under a public deterministic fixture key. Publication remains disabled in configuration.

Worker reads immediately hide expired and withdrawn items. Withdrawal prevents later fetches through the Worker. An already downloaded file can still pass offline verification until its signed expiry if its trust and review checks remain valid. A shorter signed expiry does not release the Worker cooldown early. Each hourly cleanup invocation deletes up to 100 expired rows, ordered by database expiry and release key. Unexpired cooldown tombstones are preserved. A backlog can delay physical deletion beyond the database expiry.

- Focused Python telemetry baseline, CLI, config, membership, and queue suites passed **68 tests** in 6.17 seconds after correcting one test assertion to use the store's documented `event_ref` response key.
- Companion Node Worker cohort and signed expertise suites passed **17 tests**, with the Node 20 experimental Ed25519 Web Crypto feature warning. These exercised the Worker handler against an in-memory D1 stand-in. A fresh rerun after the final Worker and test edits passed all 17 tests.
- An in-memory SQLite 3.53.1 check applied the checked-in migrations and executed the exact Worker expiry statement. Mixed expired publications and tombstones were processed in batches of 100 and 3, then 0, and one unexpired tombstone was removed at its later expiry. The live row remained. The expiry lookup used the new covering index without a temporary sort.
- Scoped Python Ruff and both checkouts' `git diff --check` passed. The mirrored deterministic fixture files were byte-identical. The signed artifact SHA-256 is `012cc8de07ef901bc40c5be28f7c4f130e1f7f53c82568dea03b7834e130e14c`.

| Verified file | SHA-256 |
| --- | --- |
| `src/ozagia/core/outcomes/telemetry_baseline.py` | `5a8f9967396876cb6d7e0cec5943eee77e40de0d4be5f2e39a5d9cfed71dbcfe` |
| `src/ozagia/integrations/outcomes/telemetry_baseline_config.py` | `5ee132adcd622254c540e374a89a90816b7abae9837f1b18d67fee822348dd04` |
| `tests/test_outcomes_telemetry_baseline.py` | `dc818e5cc4cb5ff2542f0eb56dc29cad308cf53794d7035f73b2ee77ca11d3af` |
| `tests/test_outcomes_telemetry_baseline_config.py` | `8dc44faa2eab91dc47d4c6c7280b53dfe6291e14e4af1b090f7f561fade22a10` |
| `tests/test_outcomes_telemetry_queue.py` | `fcbe8962a5cf559508dce31861362fe6213b9aa5cc21b88ac6041fddf2e0c2cd` |
| Deterministic vector in both checkouts | `625574d756d1360d0abbfebf5a7cbf8243b66ba4e9359570e0f7048ce5b00c91` |
| `website/ozagia/cohorts.mjs` | `cbf4bb3ad3518a1c33db3dc6a00d4dcc57a1efff4683967065e9cd7100da77d0` |
| `website/ozagia/tests/worker_cohorts.test.mjs` | `cde08ecb29e8c37a6827567ca4190968708b30c76c2d9165d4cb5b078e548480` |
| `website/ozagia/wrangler.toml` | `6d5e959891a954264f5a4392b9adfa7fc88ed62b28ea2b574189d79cf0786385` |
| `website/ozagia/migrations/0003_telemetry_cohort_expiration_order.sql` | `b316554a2909d0f6bf83dc89ecef843653dc846ff2e8384d19fd7dfc9294733e` |

## Additional Stage 6 local hard-cap evidence

The Podman local provider now has explicit identity regressions proving that
recovered/labeled containers with relaxed memory (above 256 MiB or zero), CPU
(above 0.5 CPU or zero), or PID (above 64 or zero) limits are rejected. The
active quota tests continue to enforce reservation admission against configured
hard windows. Podman/quota focused verification passed **31 tests, 1 skipped**;
the skip is the opt-in actual Podman lifecycle test. Ruff and `git diff
--check` passed. These strengthen local containment evidence only; they do not
supply cloud provider receipts, billing/credit coverage, provider-backed pool
return, or enrolled-host preservation at a provider boundary.
