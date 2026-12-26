# Resource grants and test entitlements

Status: the [grant and claim guide](../resource_grants.md) covers local checks,
claim and release records, and task, evaluation and harness integration. Permission,
spend and external teardown still need observations. Use the 26 November
requirements below to check each provider.

Keep grants separate from host admission
(`core.resources`) and temporary space. A resource grant describes **what a
task is allowed to use**, who approved it, what it may cost, and how it is
torn down.

## Problem

`ozagia resources` can say whether memory, disk, pids and wall time fit on
this host. Task specs can declare those limits and token/cost budgets. That is
not enough for real testing entitlements such as:

- a local Windows VM image and a host that can run it;
- a host that can run arbitrary VMs (KVM/qemu, nested virtualisation);
- a cloud account with administrator permission and an unlimited budget;
- a cloud account with administrator permission but a realistic spend/time
  budget and mandatory teardown.

A model or test harness currently has no first-class, auditable way to say
which of those it is using, whether it is actually available, what it is
allowed to spend, or whether the resources were released.

## Goals

- Named **resource grants** with kind, provider, capabilities, permissions,
  budget forecast and hard caps, lifetime, cleanup policy and approval
  requirements.
- Read-only readiness checks for local VM capability and cloud credentials
  without printing secrets or making network calls by default.
- A claim/release ledger recording session/task, grant, approval, budget,
  observed usage, cleanup status and evidence.
- Task and eval integration: a task can require grants; preflight refuses when
  they are missing; the run manifest records the grant, spend and teardown.
- An explicit gate for `admin` permissions and `unbounded` hard caps. Neither
  is available to a model by default; both require a named grant, owner/human
  approval and a recorded reason.
- A budget-review gate for projected overruns against expected use. A separate
  authorized reviewer agent may assess requirement fit and cheaper alternatives
  and approve a bounded tranche within the hard cap; it cannot raise the cap.
- Cloud grants require a teardown policy; orphaned/expired claims are reported.

## Non-goals

- A general cloud provisioner or Terraform replacement.
- Creating IAM users, roles or credentials.
- Storing cloud credentials or VM passwords in Ozagia config or state.
- Letting a model self-authorize administrator or unbounded spend.
- Proving that a cloud principal really has administrator permission without
  an explicit live check (permission is reported as unknown, not guessed).

## Resource grant schema

Declared in `ozagia/resources.toml` or `[resources]` in `ozagia/config.toml`
under `[resource_grants.<id>]`, or in a task's `[resources.grants]` list by id.

```toml
[resource_grants.local-windows-vm]
kind = "vm"                    # vm, cloud, host, service, container
provider = "qemu"              # qemu, libvirt, aws, azure, gcp, other
description = "Local Windows test VM"
capabilities = ["windows", "kvm"]
permissions = ["admin"]        # observer, user, admin
image = "/var/lib/vms/win10.qcow2"
constraints = { max_hours = 4, max_disk_gb = 120, max_memory_gb = 8 }
cleanup = "destroy"
requires_approval = false
```

```toml
[resource_grants.aws-admin-capped]
kind = "cloud"
provider = "aws"
description = "Admin test account, realistic cap, destroy afterwards"
permissions = ["admin"]
region = "us-east-1"
profile = "test-admin"        # profile name, never a key
cleanup = "destroy"
requires_approval = true

[resource_grants.aws-admin-capped.budget.hard_cap]
usd = 50.0
hours = 2
instances = 4

[resource_grants.aws-admin-capped.budget_review]
mode = "agent_or_human"
reviewer = "agent:budget-reviewer"
```

Forecasts are attached to an individual task, not the reusable grant. This
illustrates the intended fields; the task-spec table name follows the task
schema:

```toml
[tasks.windows-compatibility.budget.forecast]
expected_usd = 35.0
stddev_usd = 8.0
costing_model = "task-cost-v2"
costing_model_version = "2026-11"
cohort = "windows-vm-test-v1"
sample_count = 24
review_threshold_sigma = 1.0
```

```toml
[resource_grants.aws-admin-unbounded]
kind = "cloud"
provider = "aws"
permissions = ["admin"]
cleanup = "destroy"
requires_approval = true
risk = "unbounded hard cap; explicit owner/human approval and reason required"

[resource_grants.aws-admin-unbounded.budget.hard_cap]
unbounded = true
```

Rules:

- Expected cost and standard deviation belong to the individual task forecast,
  not the reusable resource grant. They describe the task costing model's
  predicted cost and uncertainty for that task's requirements, criteria,
  approach and eligible routes. They are not authority to spend or an
  overspend allowance. Store model/version, inputs, units, cohort, sample size
  and provenance; do not present an unsupported estimate as measured fact.
  Recompute or invalidate the forecast when task scope, model, provider, tools
  or proposed approach changes.
- `budget.hard_cap` is the absolute spend/resource ceiling for the active
  budget version. Reservations, delegated sublimits and retries all count
  against it. A budget-review approval can add only a bounded tranche within
  the remaining cap. Crossing the cap requires a new owner-authorized grant or
  budget version and fresh authorization; a model reviewer cannot override it.
- Define each task's forecast confidence threshold from calibrated costing
  model evidence (for example, a configured multiple of the task-specific
  standard deviation); do not assume a normal distribution when evidence does
  not support it. When projected completion use falls outside that task's
  expected range, pause at a safe checkpoint before more spend is reserved and
  invoke the budget-review gate. Compare forecast and actual-to-date, not only
  the current request's marginal cost.
- A budget-review agent must be separate from the requesting worker and
  authorized for that review. The reviewer's bounded inference cost is charged
  to the same parent intent budget and cannot recursively trigger a second
  reviewer. It receives the requirement/criteria, task-specific forecast and
  costing-model provenance, actuals, remaining hard cap and candidate
  alternatives. It must assess whether the outcome is worth the extra use and
  consider deterministic work, lower-cost model/provider, narrower scope,
  reuse, batching or sequence changes. It records reject, cheaper replan,
  bounded approve-within-cap or human escalation, with rationale and evidence.
- `admin` permission or `budget.hard_cap.unbounded = true` requires
  `requires_approval = true`, explicit owner/human approval on claim and a
  reason. `unbounded` additionally requires `--allow-unbounded`; without both,
  claim is refused. Agent approval is insufficient for admin or unbounded
  hard caps.
- Cloud grants must declare `cleanup = "destroy"` unless an explicit
  `--allow-keep` and approval are supplied.
- `profile`, region, image paths and environment variable **names** may be
  stored. Keys, tokens, passwords and connection strings may not; use a
  `secret://` reference or the provider's own credential chain.
- A grant is a capability, not proof of use. A claim records the actual task,
  session, approval and observed budget.

## Stages

### A — inventory and schema

Inventory current host admission, task budgets, actions/readiness, secret
references, environments, cgroups, evaluator and harness result shapes.
Identify where a grant can be checked, claimed and recorded without violating
the read-only and no-target-import rules. Produce the final schema and the
list of readiness probes (local-only versus explicitly live).

Acceptance: a written inventory with exact functions, config keys, result
fields and the places a grant must be enforced.

### B — core grants and CLI

Add `src/ozagia/core/resource_grants.py` and extend `ozagia resources`:

- `ozagia resources grants list|show ID|check ID` — read-only. `check` reports
  `ready`, `missing`, `unavailable`, `requires_approval` or `unknown`, with
  per-check detail. It never prints a secret and does not call the network
  unless `--live` is explicit.
- Local VM/host checks: `/dev/kvm`, qemu/libvirt executable, image path,
  memory/disk admission, nested-virt evidence if available. Absence is
  `missing`, not a failure of the command.
- Cloud checks: provider CLI presence, profile/config presence, region,
  identity **presence** (not values). A live `sts get-caller-identity` or
  permission probe is `--live` and records that it was checked.
- `ozagia resources claim ID --reason TEXT [--approve] [--allow-unbounded]
  [--allow-keep]` creates a bounded claim in `<state>/resources/grants/`;
  `release CLAIM [--apply]` records cleanup; an expired unreleased claim is
  reported as orphaned.
- A claim includes grant id, task/session, started/expires, approval
  kind/reason, the pinned task forecast snapshot (expected cost, standard
  deviation, costing-model version, inputs/source and confidence/sample
  metadata), hard-cap version, review decisions, reserved and observed spend,
  cleanup policy and status. It contains no credentials.
- `ozagia resources grants status` lists active, expired and orphaned claims.
- JSON is stable; refusals exit 1; no grant is auto-created.

Acceptance: a local VM grant reports ready only when the image and KVM/qemu are
present; an AWS grant shows the task's expected use and uncertainty separately
from its grant hard cap, and never claims administrator just because a profile
exists; an unbounded hard-cap grant is refused without both approval flags.

### C — task, eval and harness integration

- Task specs may declare `[resources] grants = ["local-windows-vm"]`, a
  task-specific expected cost and standard deviation from a named costing
  model, and an applicable hard cap from the task, intent and resource grant.
  Validation checks the grant id; preflight checks readiness and initial
  approval; the runner claims before work and releases in `finally`.
- Tasks may configure a budget-review gate with a separate reviewer agent or
  human. Forecast-to-complete is checked at safe checkpoints; forecast drift
  triggers review before additional reservations, not after the hard cap is
  reached. Reviewer approval is bound to task/intent revision, criteria,
  forecast snapshot, proposed tranche and policy version.
- A missing/unready grant refuses the task with a typed check; it does not
  silently run with less capability.
- The run manifest records grant ids, claim id, approval reason, budget,
  observed cost/time and cleanup status. An unreleased claim is an explicit
  warning.
- The eval/agent harness accepts `--resource-grant ID` (repeatable), claims
  before the run, releases after, and reports the same fields. It never passes
  credentials to the model; only non-secret names/paths and the grant id.
- MCP exposes read-only `dev_resource_grants` (list/status); no claim/approve/
  release tool by default. A model cannot self-authorize admin or unbounded.
- A `ozagia resources run --grant ID -- <cmd>` convenience wrapper may be
  added only after the claim/release ledger exists. It sets non-secret env,
  enforces the wall budget and releases on exit.

Acceptance: a task requiring `local-windows-vm` refuses on a host without KVM;
a capped AWS grant records its budget and releases; an admin/unbounded grant
without approval never starts.

### D — guardrails, teardown and evidence

- Approval records: reviewer identity/kind, when/why, grant, task/session,
  requirement assessment, alternatives considered, forecast snapshot, actual
  use, approved tranche, remaining hard cap, permissions and cleanup policy.
  Approval is not reusable across grants, sessions, budget versions or changed
  intent criteria.
- Cleanup verification: after `release`, check that the claim is closed and
  report `cleanup: done|failed|unknown`. An orphan/expired claim is surfaced
  in `resources status` and the task manifest; it must not be hidden.
- Budget accounting: record each task's expected value, standard deviation,
  costing-model version/inputs/provenance, projected completion use and
  observed cost/time/instances where the caller supplies them; unknown stays
  unknown. Track calibration and forecast error across comparable work. Never
  infer AWS spend from local measurements.
- Secret handling: grant config and claims contain names/refs only; resolved
  credentials stay at the child/provider boundary and are redacted from logs.
- Capabilities/status docs: `cap:resources.grants`; `ozagia status` may show
  active/orphaned claim counts without network or credential reads.
- A kill/expiry policy is explicit: an expired claim is reported, not silently
  deleted, and its teardown remains the operator's action.

## Acceptance examples

1. **Local Windows VM** — `grants check local-windows-vm` reports image,
   `/dev/kvm`, qemu and memory/disk readiness; if the image is absent it is
   `missing`, not an exception.
2. **Arbitrary local VMs** — a `host` grant with `capabilities = ["kvm"]`
   reports whether the host can run VMs; it does not launch one.
3. **AWS admin, unlimited budget** — a grant with `unbounded = true` and
   `admin` is never ready by default; claim requires `--approve` and
   `--allow-unbounded` and records the reason. A live permission check is
   optional and marked `unknown` when not run.
4. **AWS admin, task forecast and grant hard cap with teardown** — the task's
   expected spend, standard deviation and costing-model provenance are shown
   separately from the resource grant's `hard_cap`; `cleanup = "destroy"` is
   shown in `check`. A projected overrun pauses for independent review. The
   reviewer can recommend a cheaper route or approve a bounded tranche within
   the cap, but cannot raise it. The claim records forecast, approval and
   actual use; release reports cleanup done/failed/unknown and an unreleased
   claim is an orphan.

## Safety rules

- No credential, token, password or connection string in config, registry,
  claims, logs or model context.
- No network in list/show/check by default; `--live` is explicit and records
  that it ran.
- No model-initiated resource claim or self-approval. A separately identified,
  authorized reviewer agent may approve a bounded overrun tranche within the
  hard cap. Owner/human approval remains required to raise a hard cap or
  authorize admin/unbounded use.
- No silent downgrade: a task requiring a grant refuses rather than running
  with fewer permissions.
- Cloud/admin grants require an explicit cleanup policy; `keep` needs a
  separate approval.
- Unknown permissions/usage remain unknown; never report a grant as
  administrator or a spend as exact without evidence.

## Reconcile reservations with actual use

Combine a short interactive job, a background index and a cancelled model fixture
under a fixed synthetic budget. Record requested, reserved, consumed and released
resources per scope. Exercise crash recovery and expiry with a controlled clock.

Verify no double release, no reuse of an expired grant and no starvation of
interactive work. Report wait time, peak simultaneous reservations and stranded
capacity. Show unknown provider costs explicitly.
