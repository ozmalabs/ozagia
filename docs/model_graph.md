# Model graph, similarity and advisory matching

## Inference mesh resource

### Default local turns

The terminal workflow, agent service and project runner route Muse Glimmer
(`muse-glimmer/glimmer`) and the approved local Qwen worker
(`llama-cpp/qwen4-35b-a3b`) through the SDK by default. When the standard
`opencode` command has no explicit selection, Ozagia reads its configured
default before planning. The selected model remains pinned. Each OpenCode
invocation, including planning, budget review, retries and handovers, gets
its own reservation. A denied or uncertain call never falls back to a direct
retry. Tools, edit tickets, verification, cancellation and project quotas
remain under the existing coordinator and runner.

Local preferences and receipts live under `~/.ozagia-inference/` in a
private database keyed by the canonical project path. A lock incompatible
with an explicit role or project pin blocks execution. Other providers,
custom launchers with no selected model and native OpenCode UI sessions
retain their existing transport. No external model is enabled by default.
The built-in graph records logical launch slots, zero marginal local token
charges and provisional speed and quality values. It assumes the named
providers are operator-configured local services. A preview is a scheduling
estimate, not an availability probe. Token totals come from OpenCode step
events; missing usage, cancellation or an overrun retains the reservation
for reconciliation. Host-side provider limits remain necessary.

`ozagia.integrations.ozma.inference_mesh.materialize` joins a `models.catalog`
snapshot to operator-supplied account, system and pool offers. It reuses the
existing task filters and suitability scores and translates USD per million
tokens into integer microUSD per million. Missing prices require explicit
offer rates. An unknown context size requires trusted supplemental metadata.
Use trusted catalogs only; repository settings do not grant external access.

Publish with `sdk.Mesh.publish` and bind `inference:<mesh>` through the SDK
resolver. `request(resource, catalog.settings, text, request_id=..., deadline_ms=...,
input_limit=..., output_limit=...)` previews by default. `execute=True` requests
one admitted invocation. The host binds the input separately to the ID and
validates its token bounds. `chat_dispatch(resolve)` adapts a trusted host's
endpoint, account credential, native model ID and prompt to one text call.
No endpoint or credential is read from the demand. Task mappings are soft
preferences; use SDK `locks` for exact binding. See the SDK's
`docs/inference-mesh.md` for accounting, evidence and policy semantics.
`WorkerMesh.run` reserves a whole bounded OpenCode worker, including its
tool loop. The trusted launcher must enforce the selected binding, workspace
and aggregate token limits. Supply a fresh request ID per attempt. Usage
settlement only confirms consumption. The project verifier still decides
acceptance. Missing usage leaves a reservation for reconciliation.

### Local agent service controls

The browser's **Mesh usage** section shows aggregate consumption for the
service principal. Use **Refresh usage** to reload it without changing any
preferences. Pending cost covers unresolved reservations only.

### Offline engineering qualification

For a trusted, isolated project-runner export, use a JSON usage export or
read the SQLite authority directly with `--mesh`:

```sh
python -m ozagia.integrations.ozma.inference_qualification usage.json state/journal.jsonl --principal pilot
python -m ozagia.integrations.ozma.inference_qualification owner.db state/journal.jsonl --principal pilot --mesh lab
```

The report checks the journal chain, joins independent verification records
to their attempts and counts all retries in token, charge and elapsed totals.
It reports gross reservations across attempts separately from actual charges.
The policy key is the runner assignment digest. The default support threshold
is ten complete work trajectories; the report never promotes a model or
modifies a graph. Authenticate both input files before use. The database
reader selects one mesh and principal in read-only mode. A shared ledger
may include unrelated orders for the same mesh and principal; these count as incomplete and prevent a
positive support result. Use a dedicated authority for controlled trials.

The coordinator persists `mesh_requests` in dispatch order before launching
each worker turn. The project runner includes the IDs in independent test
evidence. Replay counts a worker attempt once even when it used several
invocations, including tool recovery or context handover. A request ID can
belong to only one attempt. Older pilot records without IDs use the attempt
ID as their request key. Invalid or oversized lists (over 32 IDs) prevent
qualification. Interactive turns without independent verification
remain unqualified. No prompt or transcript is needed to replay the run.

#### Timing and paired comparisons

Append `--timing` to either replay command to compare the latency recorded
at selection with the receipt duration. Error is actual minus forecast in
milliseconds. The report groups by a hash of the deployment and task, excluding
changing availability, speed and timing inputs. It shows median and 90th
percentile absolute error, mean signed error, unresolved orders and missing
forecasts. Hashes allow correlation; keep reports private. Selection forecasts
can reflect output ceilings, so avoid treating them as expected generation time.

To compare isolated trials, supply a trusted local JSON manifest to
`python -m ozagia.integrations.ozma.inference_qualification --compare trials.json`.
Replace the placeholders with full runner policy digests and actual work IDs:

```json
{
  "baseline": "BASE_DIGEST",
  "min_pairs": 10,
  "runs": [
    {"policy":"BASE_DIGEST", "usage":"base/usage.json", "journal":"base/journal.jsonl",
     "principal":"pilot", "cases":{"work-a":"registry-01"}},
    {"policy":"CANDIDATE_DIGEST", "usage":"trial/mesh.db", "mesh":"lab",
     "journal":"trial/journal.jsonl", "principal":"pilot", "cases":{"work-b":"registry-01"}}
  ]
}
```

Paths resolve relative to the manifest. Assign the same case label only for
equivalent inputs, acceptance criteria and budgets. Use a distinct label per
repetition. Each run must contain a single pinned policy and a complete case
mapping. Only pairs with known final outcomes contribute to candidate-minus-
baseline totals, including failed attempts and repairs. A win means only the
candidate passed. Missing, duplicate or incomplete pairs prevent eligibility.
Eligibility describes sample coverage; it never changes routing.

#### Prepare a calibration candidate

For an authenticated, isolated trial, supply the original private graph and
the ledger and journal for a single principal and policy:

```sh
python -m ozagia.integrations.ozma.inference_calibration graph.json owner.db state/journal.jsonl --sqlite --principal pilot --output candidate.json
```

Omit `--sqlite` for an exported usage array. The output file is created
exclusively with private permissions and contains the graph and support counts.
Without `--output` only the summary is printed. The command cannot publish.
Missing orders, unresolved receipts, mixed policies or stale revisions stop
the proposal. At least ten complete trajectories are required. For each
supported model/task, the final verified outcome of each complete trajectory
counts once, with ten prior observations at the original suitability score.
Mixed-model or mixed-task trajectories are excluded from quality updates.
For each offer with sufficient settled invocations, the lower median of
positive timing errors (fast calls count as zero) adds up to 60 seconds to
`overhead_ms` per revision. This does not alter billing, TTFT or throughput.
It corrects persistent underestimation only. These thresholds are heuristics.

Review the candidate and compare held-out workloads before any separately
authorized publication. A provisioned owner must check the original revision
using `owner.publish(candidate['graph'], expected=candidate['expected'])`.
The default local mesh remains pinned to its built-in topology. Never replace
that database with a calibrated graph. Older consumers must upgrade before
accepting `overhead_ms`.

#### Review a candidate on separate observations

Generate a fresh proposal with a training digest, then use isolated runs of
the same runner policy, principal and baseline graph. Supply trusted local
exports. Add `--sqlite` when both usage inputs are SQLite ledgers.

```sh
python -m ozagia.integrations.ozma.inference_review graph.json candidate.json \
  --training train/usage.json train/journal.jsonl \
  --holdout test/usage.json test/journal.jsonl --principal pilot
```

The reviewer reconstructs the proposed changes from training evidence and
checks both revisions. Only supported changes to existing quality scores and
bounded execution overhead are accepted. The reviewer rejects overlapping
request, work, trajectory, attempt or evidence identities. Operators must
still ensure that differently named examples are independent and authenticate
the exports. Digests bind inputs for reproducibility; they do not establish provenance.

The report compares both forecasts against the same held-out observations.
Latency uses mean absolute error in milliseconds per invocation. Quality uses
the mean squared difference between the score divided by 10,000 and the final
binary verification outcome (Brier score). This tests suitability scores as
probability estimates; it does not establish that they are calibrated. Mixed
model/task trajectories are excluded from quality scoring. Lower errors are
better. Inspect counts of under-supported and regressed groups, including
changed groups with no observations. This comparison cannot predict outcomes
on routes that were never executed. It grants no approval and never publishes.

#### Controlled rollout and rollback

`ozagia.integrations.ozma.inference_rollout` is a private embedding API for
an operator-provisioned SDK authority. It has no CLI or browser write route.
The built-in `local-` mesh namespace is excluded. The host must own the
database exclusively, pin a distinct signing identity per authority, enforce
operator access and authenticate the evidence files. Do not expose the SDK
owner, raw database, or initialization operation to clients.

1. Call `initialize(owner, mesh)` before collecting a decision. It installs
   generation tracking and a private transition log. Read the returned
   revision and generation. Every SDK replacement advances the generation,
   even when restoring the same revision.
2. Reproduce the proposal and run `review` on separate observations with
   verified work identities. The decision references the canonical SDK
   `_digest(report)`. Every changed group needs the configured sample floor
   (at least ten), no regression, no mixed trajectories, and at least one
   metric must improve strictly. This is an eligibility check only.
3. Construct `Rollout(owner, mesh, signer=..., key=..., authorize=...)` from
   trusted host settings. `authorize(signer, mesh, action, point)` must return
   exactly `True` for the specific operation. It runs under the write lock;
   use a bounded local check that never calls back into the database.
4. `promote(proposal, training, holdout, event=...)` takes two authenticated
   `(rows, outcomes)` pairs. It recomputes the review. A separate operator
   decision is required for `rollback(event=...)`, which restores only the
   immediate predecessor of the current promotion. Intervening publication,
   unresolved reservations or expiry prevent the transition.

The signed Delta envelope has scope `inference:<mesh>`, kind
`org.ozma.inference-rollout/1`, empty parents and exactly these reference
fields: `action` (`promote` or `rollback`), `expected` and `target` revision
hashes, `review_digest`, current `generation`, `issued_ms` and `expires_ms`.
Validity is at most five minutes. Rollback reverses the revision pair and
uses the original review digest and the new generation. No signer is bundled.
The graph replacement, generation increment, signed decision and private
recovery snapshot commit together. `history()` omits graphs and signatures.
Database owners can bypass SQLite triggers; protect backups and prevent
restoring stale generations. The API does not coordinate replicated owners.

#### Verify rollout history after restart

Use a consistent private SQLite snapshot and independently pinned Ed25519
public keys. Repeat `--key` for each historical signer, using distinct IDs.

```sh
python -m ozagia.integrations.ozma.inference_rollout owner.db --mesh lab \
  --key operator operator-public.pem --previous trusted-checkpoint.json
```

This command opens the database read-only. It checks the tracking triggers,
prior graph revisions, signed decisions at their recorded publication times,
and immediate rollback targets. Standard output contains only the mesh name,
generation, current revision, record count, schema and history digest. Store
the returned checkpoint separately under authenticated operator control.
Never overwrite the input checkpoint by redirecting output to the same file.

Use `audit(path, mesh, keys=...)` without a previous checkpoint only for
initial inspection. Without a trusted checkpoint a restored database may
be internally consistent but stale. Pass the last trusted checkpoint as
`previous=` to `audit`, `promote` and `rollback` to detect truncation,
prefix changes and unexplained generation gaps. A direct SDK write after
the checkpoint requires independent reconciliation. A successful transition
returns its next checkpoint; a lost reply can be reconciled by auditing
against the prior one. Configure retired verification keys via `historical_keys`
on `Rollout`; these cannot authorize new decisions. The history check cannot
prove the host clock, the authorization callback's behavior, or the origin
of a checkpoint. Audit cost grows with retained history.

`ozagia agent-service mesh_usage` reports settled and unresolved requests,
settled input/output tokens, summed elapsed milliseconds, actual microUSD and
microUSD held by unresolved orders for the service principal. System operators
can also read `GET /api/system/inference/mesh/usage`. The host must allow the
`usage` operation. Neither surface exposes individual routes or request data.

### Provisioned deployments and signed allowances

Embedding hosts can inject an execution-capable `WorkerMesh` into
`AgentService(..., inference_mesh=host)` or `AgentWorkflow(..., turn_mesh=host)`.
The SDK selects among eligible offers for the **same pinned model**. The host
must authorize each operation, admit the reservation, restrict permitted offers,
and supply a launcher that enforces the precise account, system, session store
and token ceilings. No direct fallback occurs when admission fails. The CLI
settings-only database cannot grant these permissions.

Use `ozagia.integrations.ozma.inference_accounts.ingest` with the current
snapshot, revision, pinned signer key and required per-account ceilings.
The signed usage must exclude this authority's own orders; the SDK adds its
settled and outstanding orders separately. A provider reporting gross totals
needs reconciliation upstream before signing. Updates narrow ceilings and
shorten graph validity. Renew the topology and refresh allowances together
before expiry. A signed observation cannot change the accounting window.

### Service configuration

The service exposes its default local mesh automatically. To inspect a
separate settings-only mesh, use `--mesh-settings /private/owner.db --mesh-name lab`
to attach a pre-provisioned private database outside the workspace. This
exposes settings and preview for the service account (`uid:<uid>`); it does
not authorize execution. The owner must explicitly configure the worker
adapter for execution under that same principal. Attaching an alternate
settings database does not change the default local execution authority.

```sh
ozagia agent-service inference_preferences
ozagia agent-service set_inference_preferences '{"expected":null,"policy":{"local_only":true,"locks":{"module_build":"muse-glimmer/glimmer"},"weights":{"quality":5,"latency":2}}}'
ozagia agent-service inference_route_preview "{\"task\":\"module_build\",\"input\":2000,\"output\":500,\"deadline_ms\":$(($(date +%s)*1000+60000)),\"policy\":{\"disclosure\":\"summary\"}}"
```

Use `null` only on first save; thereafter send the revision from the read.
Saving replaces the whole policy and is refused while the service is busy.
Preview reserves no capacity. Do not expose the local owner socket to other users.

In the browser, open **Inference routing → Inference mesh**. A system operator
with a writable named session can review a replacement JSON policy, preview a
task with a 60-second deadline, and sign in again to save. Current constraints
still apply to route previews. Leave the task blank to review a policy change
that would replace a conflicting lock. The service checks the mesh, principal
and previous revision on save. The preview does not launch a worker.

## Optional Astra routing

For an operator-defined setup, set `OZAGIA_INFERENCE_ROUTES` to an absolute
path outside the workspace, owned by the operator and mode 0600. The SDK
validates the setup and resolves named routes against its revision. Example:

```json
{"schema":"org.ozma.inference-routes/1","default":"muse-glimmer/glimmer",
 "roles":{},"routes":{"design":"9router/gpt-6.3-astra","escalation":"9router/gpt-6.3-astra"}}
```

The file takes precedence over the shorthand below. Its default must match
the explicitly selected model. Keep `roles` empty here; saved role pins and
managed launch profiles bypass dynamic routing. A route may also target a
local provider. OpenCode still manages endpoints, credentials and transport.
The separate launch catalog accepts `org.ozma.inference-profiles/1` and the
legacy `ozagia.inference_profiles.v1`. The graph-only inference contract
remains restricted to zero model calls.

Set `OZAGIA_ASTRA_ROUTING=1` in the interactive Ozagia process and select
`muse-glimmer/glimmer` as the single model to permit routing to
`9router/gpt-6.3-astra`. This can transmit requests, recent conversation,
and workspace data to the configured provider and may incur charges.
Leave it unset for local-only operation. No keys are stored in the profile.

`Escalate: diagnose this failure` explicitly selects Astra. Requests such as
`Design a distributed scheduler` also select Astra for planning and workers.
This is a keyword heuristic on the current request. For routine requests,
Glimmer remains the worker; a rejected or incomplete plan uses Astra for the
existing retry only. No extra attempts are allocated. Budget and permission
escalations still stop for a decision. Explicit `/implement` requests,
role-specific configurations, benchmark runs and unattended project policies
do not use this automatic route.

`ozagia.core.model_graph` adds an approximate map around the model registry in
`ozagia.core.models`. It answers questions such as:

- Which family, type and size class does a discovered model belong to?
- Which models are nearest to this one in model space?
- Which available models fit a code-review, PDF or document task?
- Which tool format fits a model best?

It is **advisory**. It never calls a model, contacts a provider or changes
`models.resolve`. Nothing is routed automatically. The core module is
standard-library only, and the profiles are curated approximations rather than
authoritative provider metadata.

The [adaptive routing proposal](plans/2026-12-17_adaptive_model_routing.md)
uses this inventory as input. Observed ability, task difficulty, user cost and
endpoint readiness are separate from model similarity.

```python
from ozagia.core import model_graph

graph = model_graph.graph(root)                  # bounded nodes + edges
near = graph.neighbours("openai/gpt-5", limit=3)
req = model_graph.requirements(root, "diff_review")
result = model_graph.match(root, req, limit=5)   # ranked, advisory
```

## Node schema

One `ModelNode` is built for each record in `models.catalog(root)`, so the
registry still decides which models exist, their availability and their
locality. The graph adds profile metadata:

| Field | Meaning |
| --- | --- |
| `id`, `provider`, `model` | The OpenCode id and its split parts. |
| `family` | Base family such as `claude`, `gpt`, `gemini`, `llama`, `muse`, `qwen`, `mistral`, `deepseek`, `gemma`, `phi`, `grok`, `command`, `nemotron`; an inferred name otherwise. |
| `variant` | The variant within the family: `opus`, `sonnet`, `haiku`, `mini`, `flash`, `pro`, `coder`, `r1`, a parameter size such as `70b`, or `default`. |
| `type` | Primary mode: `chat`, `reasoning`, `code`, `multimodal`, `embedding`, `image` or `audio`. |
| `size_class` | `tiny`, `small`, `medium`, `large`, `frontier` or `unknown`. |
| `params_total_b` | Total parameters in billions, or `null` when undisclosed. |
| `params_active_b` | Active parameters for a mixture-of-experts model, or `null`. |
| `context` | Context window in tokens, or `null` when unknown. |
| `input_cost`, `output_cost` | USD per million tokens, or `null` when unknown. |
| `modalities_in`, `modalities_out` | `text`, `image`, `pdf`, `audio`, `video`, `embedding`. |
| `capabilities` | `tools`, `vision`, `audio`, `pdf_native`, `long_context`, `structured_output`, `computer_use`, `code`, `reasoning`. |
| `tool_formats` | `apply_patch`, `replace`, `whole_file`, `library_call`, `cli`, `mcp`, `native_pdf`. |
| `local`, `remote` | `true`/`false` only when configuration declares locality, else `null`. |
| `status` | `available` (listed by `opencode models`) or `unknown`. |
| `source` | `profile`, `override`, `external` or `inferred`; a cached source id (for example `models-dev`) when imported metadata supplied the node. |
| `confidence` | `curated`, `declared`, `external` or `inferred`. |
| `profile_source` | The short source note of the matched profile, or the cached source/provenance note. |
| `notes` | A short caveat, for example "closed weights; parameter count undisclosed". |
| `catalog_source` | How the record entered the catalog: `opencode`, `settings`, `config` or `override`. |

`to_dict()` is the JSON shape used by the CLI and reports.

## Families, types and sizes

A family is a base model line, not necessarily a provider. `openai/gpt-5` and
`openai/codex-mini` are both family `gpt`; `anthropic/claude-opus-4-1` and
`anthropic/claude-sonnet-4-5` are both `claude` with different variants. The
provider stays a separate edge in the graph.

The type records the primary mode. Claude is `reasoning` even though it accepts
images and PDFs; the modalities and capabilities carry that information. A
model that is both text and image is `multimodal` when that is its defining
mode, and `chat` otherwise.

Size classes are deliberately coarse:

| Size class | Typical meaning |
| --- | --- |
| `tiny` | under about 4B parameters, or a nano/mini closed tier |
| `small` | about 4B to 15B, or a small closed tier |
| `medium` | about 15B to 80B, or a mid closed tier |
| `large` | about 80B to 400B, or a large closed tier |
| `frontier` | 400B and above, or a flagship closed tier |
| `unknown` | no reliable size |

Closed families use `size_class` and leave `params_total_b`/`params_active_b`
`null`. Open-weight profiles include numeric parameters only where the value is
public. An inferred node parses an explicit size token from the id (for example
`7b` or `30b-a3b`) but does not guess a context window or a price.

## Profiles and precedence

Built-in profiles live in the packaged
`src/ozagia/core/model_profiles.toml`. They use `fnmatch` patterns against the
lower-case model name, specific variants first and a generic family profile
last. The file also records a short `source` and human `notes` per profile.

Node metadata precedence is:

```text
exact [model_graph.models."provider/model"] override
  > external metadata passed to graph(..., external=...)
  > repository [model_graph.families] pattern
  > built-in model_profiles.toml pattern
  > inferred from provider/model id
```

External metadata is a plain mapping of model id to the same supported fields.
It is merged after the curated/inferred layer and before explicit repository
overrides. Nothing is fetched: a later cached importer passes the mapping in.
Unknown external fields are reported like unknown configuration keys; known
fields with an invalid type are rejected.

Task requirements have their own precedence:

```text
exact model override (for node metadata)
  > repository [model_graph.tasks.<class>] override
  > built-in task profile
  > explicit requirements (which extend capabilities/tool formats)
```

The task layer does not rename a model's family. It changes the requirements
used by `requirements()` and `match()`. Unknown ids still get an inferred
family and `confidence: "inferred"`; they are not assigned invented parameter
counts, context or prices.

### External metadata

`graph`, `neighbours`, `match`, `tool_fit` and `tool_matrix` accept an optional
`external=` mapping:

```python
external = {
    "openai/gpt-5": {
        "context": 400000,
        "input_cost": 1.25,
        "output_cost": 10.0,
        "modalities_in": ["text", "image", "pdf"],
    },
}
graph = model_graph.graph(root, external=external)
```

Each value accepts the same fields as a `[model_graph.models]` override,
including `profile_source`. A field present externally replaces the curated or
inferred value; fields it omits keep the curated value, or stay `null` when
nothing is known. `null` is never turned into a guessed number. When external
metadata supplies a parameter count but no size class, the coarse size class is
derived from that count. An explicit repository override still wins for every
field it sets. Nodes that received external fields report `source: "external"`
and `confidence: "external"` unless the mapping sets those fields itself; an
explicit override reports `source: "override"` and `confidence: "declared"`.

### Cached data sources

`ozagia.core.model_sources` implements the explicit cache/import seam for
models.dev, LiteLLM, OpenRouter and Epoch AI. `graph`, `similar`, `match` and
`show` load valid cached snapshots by default and pass the merged mapping as
`external=`. Use `--source SOURCE` to select one or more, or `--no-sources` to
use curated profiles only. Cached metadata never changes `models.resolve`.

```bash
ozagia-models sources --root .
ozagia-models sync models-dev --allow-network --root .   # explicit opt-in
ozagia-models import models-dev ./snapshot.json --root . # offline
ozagia-models graph --source models-dev --root . --json
```

The merge precedence is `models-dev` > `litellm` > `openrouter` > `epoch`, with
field-level gap filling. Missing, malformed and stale caches are reported in a
`sources` object and are never fetched while building a graph. See
[model_sources.md](model_sources.md) for the source table, licences, cache
metadata, commands, field mapping and limitations.

## Distance

`distance(a, b, weights=None)` accepts two `ModelNode` objects (or their
mappings) and returns:

```json
{"distance": 0.2145, "similarity": 0.7855,
 "components": {"family": 1.0, "variant": 0.0, "...": 0.0},
 "weights_used": {"family": 0.2, "...": 0.08},
 "coverage": 0.92,
 "missing": ["params"]}
```

It is a weighted Gower-style indicator over known features:

| Feature | Comparison |
| --- | --- |
| `family` | equal / not equal |
| `variant` | equal / not equal |
| `type` | equality with a small affinity table between chat, reasoning, code and multimodal |
| `size` | ordinal over tiny/small/medium/large/frontier; `unknown` is skipped |
| `params` | `log1p(total or active)` normalized at 2000B |
| `context` | `log1p(tokens)` normalized at 10M |
| `cost` | `log1p` of the mean known input/output cost, normalized at $1000/M |
| `capabilities` | Jaccard |
| `modalities` | Jaccard over `in:`/`out:` modality pairs |
| `tool_formats` | Jaccard |

Default weights are:

```text
family .20  variant .08  type .12  size .12  params .08
context .08  cost .06  capabilities .12  modalities .07  tool_formats .07
```

The distance is `1 - weighted average similarity` over the features known for
both nodes. `coverage` is the known weight divided by total effective weight,
so it says how much of the comparison was actually possible. Identical ids are
exactly `0.0` with full coverage. The result is symmetric, deterministic and
bounded in `0..1`.

Caveats:

- Missing metadata is skipped, not imputed. A pair with only `family` known is
  not comparable to a pair with every field known.
- Because coverage varies by pair, this is a **similarity indicator, not a
  strict metric**. Triangle inequality and transitivity do not hold.
- Setting a weight to `0` disables that feature. Weights are merged over the
  defaults; omitted weights keep their default.
- Curated prices and context values are approximate and may be stale.

## Graph edges

`graph(root, ...)` returns nodes plus bounded edges:

| Kind | Meaning | Edge weight |
| --- | --- | --- |
| `family` | Consecutive nodes of the same family, sorted by id | 1.0 |
| `provider` | Consecutive nodes from the same provider | 0.75 |
| `similarity` | Undirected nearest-neighbour edges above the threshold and within top-k | the similarity |

Defaults and bounds are `MAX_NODES=500`, `MAX_EDGES=2000`, top-k `3`, and a
similarity threshold of `0.55`. Family and provider edges form a chain rather
than a clique, so a large family stays bounded. `truncated`, `omitted_nodes`
and `omitted_edges` report any cut. Every edge carries `kind`, `source`,
`target`, `weight`, `similarity` and `coverage`.

`neighbours(model_id, limit=5)` recomputes the same distance over the graph and
sorts by `(-similarity, id)`, so ties and repeated runs are deterministic.

## Task requirements and matching

`requirements(task=None, capabilities=(), tool_formats=(), local_only=False,
min_context=None, max_cost=None, size=None, type=None)` returns a
`Requirements` value. Built-in task profiles exist for:

| Task | Key requirements |
| --- | --- |
| `code_review` | tools, code, reasoning, long context; apply-patch/replace; 64k context |
| `diff_review` | tools, code, structured output; apply-patch/replace; 32k |
| `paper_triage` | PDF, long context, reasoning, structured output; native PDF; 128k |
| `repo_scan` | tools, code, long context; CLI/library; 64k |
| `test_triage` | tools, code, reasoning; apply-patch/CLI; 32k |
| `pdf_edit` | PDF, vision, tools, structured output; native PDF; 128k |
| `document_extract` | PDF/image, vision, long context, structured output; 128k |
| `image_review` | vision, reasoning, structured output; image input; 32k |
| `research_summarize` | long context, reasoning, structured output; 128k |
| `model_classify` | structured output, reasoning; advisory only |
| `module_build` | tools, code, long context, structured output; 64k |
| `log_triage` | tools, code, structured output, long context; 64k |
| `security_review` | tools, code, reasoning, long context; 128k |

Explicit capabilities and tool formats extend the task profile. Repository
`[model_graph.tasks.<class>]` tables replace the built-in values for the keys
they set.

`match(root, requirements, limit=5)` applies these **hard filters**:

- `local_only`: the model must be explicitly declared local;
- `min_context`: the context must be known and at least the minimum;
- `max_cost`: the cost must be known and at most the maximum;
- every required capability;
- every required input/output modality;
- an explicitly required model type.

A model that passes the filters but has `status: "unknown"` is listed in
`not_assessed` with its status; it is not silently dropped. A model that fails a
hard filter is listed in `excluded` with the reason. Only `available` models are
ranked. `size` is a preference (the maximum acceptable class), not a hard
filter.

Ranking weights:

```text
capability coverage .30   tool-format coverage .15   type fit .10
size fit .10              context headroom .12        cost .10
availability .08          task family preference .05
```

Each candidate reports `score`, `components`, `reasons`, its family/type/size,
status, capabilities and tool formats. Ordering is by score descending and id
ascending. The result also includes `source: "advisory"`, `task`,
`requirements`, `selected`, `candidates`, `excluded`, `not_assessed`,
`discovery`, `warnings` and unknown configuration keys.

### Examples

Code review:

```bash
ozagia-models match --task code_review --root .
ozagia-models match --task diff_review --capability structured_output \
  --tool-format apply_patch --min-context 64000 --root .
```

PDF work:

```bash
ozagia-models match --task pdf_edit --root .
ozagia-models match --task document_extract --modality pdf \
  --type multimodal --min-context 128000 --root .
```

The second form uses the PDF profile and then narrows to multimodal models with
enough context. The result is advice: review the reasons and still use
`models.resolve` for the deterministic configured choice.

## Configuration overrides

All graph overrides are read with
`ozagia.config.load_config_section(root, "model_graph")`, so the legacy
`.ozagia.toml` wins for keys it defines and `ozagia/config.toml` fills the rest.
No settings-registry registration is required.

```toml
[model_graph.models."openai/gpt-5"]
context = 400000
capabilities = ["tools", "vision", "long_context", "pdf_native"]
tool_formats = ["replace", "whole_file", "native_pdf"]
notes = "repository override"

[model_graph.families.acme]
patterns = ["*acme-*", "*fable*"]
type = "code"
size_class = "medium"
source = "repository family declaration"

[model_graph.tasks.diff_review]
capabilities = ["tools", "code"]
tool_formats = ["apply_patch", "replace"]
min_context = 64000

[model_graph.weights]
family = 0.25
capabilities = 0.10
cost = 0.0
```

Supported model fields are `family`, `variant`, `type`, `size_class`,
`params_total_b`, `params_active_b`, `context`, `input_cost`, `output_cost`,
`modalities_in`, `modalities_out`, `capabilities`, `tool_formats`, `local`,
`source`, `confidence`, `notes` and `profile_source`. Family declarations use
`patterns` plus the same metadata fields. Unknown keys are reported in the
graph report under `unknown_keys` and as warnings; they are not fatal. A known
field with an invalid type or range is a `ModelGraphError`.

## Tool fit

`tool_fit(root, model_id, tools)` accepts plain descriptors or objects with
`id`, `format`, `provides` and `preferred_by` attributes, so a future toolchain
module can pass its own values:

```python
model_graph.tool_fit(root, "openai/gpt-5", [
    {"id": "patch", "format": "apply_patch", "provides": ["code"]},
    {"id": "pdf", "format": "native_pdf", "provides": ["pdf_native"]},
])
```

Each combination is annotated with format match (direct, near-equivalent or
unsupported), capability coverage and preference match, then ordered by fit.
`tool_matrix(root, tools)` ranks pairs across the graph. No tool is executed.

## Commands

```text
ozagia-models graph [--root R] [--json] [--max-nodes N] [--max-edges N]
                    [--top-k K] [--threshold F]
                    [--source SOURCE]... [--no-sources]
ozagia-models show MODEL [--root R] [--json]
                   [--source SOURCE]... [--no-sources] [--with-metadata]
ozagia-models similar MODEL [--limit N] [--root R] [--json]
                     [--source SOURCE]... [--no-sources]
ozagia-models match [--task CLASS] [--capability X]... [--tool-format F]...
                    [--local] [--min-context N] [--max-cost N]
                    [--size CLASS] [--type TYPE] [--modality M]...
                    [--limit N] [--root R] [--json]
                    [--source SOURCE]... [--no-sources]
ozagia-models sources [--root R] [--json]
ozagia-models sync SOURCE [--allow-network] [--timeout S] [--max-bytes N]
                        [--root R] [--json]
ozagia-models import SOURCE PATH [--root R] [--json]
```

Existing `list` and `resolve` commands are unchanged. `show` keeps the
registry JSON shape and adds a `profile` object; `--with-metadata` (or an
explicit `--source`) also adds the cached `metadata` and a `sources` report.
`show` uses valid caches by default; `--no-sources` keeps the curated view.
Text output adds the graph fields and, with metadata, the provenance. `graph`
text output is capped at 40 nodes and 40 edges for readability; `--json`
contains the bounded graph and a `sources` object. `similar` and `match` print
compact, model-facing lines with ids, family/type/size, status, score and
reasons, followed by a source-cache summary.

`graph`, `similar`, `match` and `show` use valid cached metadata by default
in the documented precedence order. `--no-sources` disables it. `sync` refuses
to open a socket without `--allow-network`; `import` is offline.

Exit status is `0` on success and `2` for validation, configuration or IO
errors, including an unknown model id for `show`/`similar` and an invalid
`--size`/`--max-nodes`.

## Limits and gaps

- Profiles are curated and approximate. A provider may change pricing,
  context, modalities or tool support without notice.
- Closed models keep `params_total_b`/`params_active_b` `null`; undisclosed
  context and cost also stay `null`. The graph does not infer them from a name.
- Matching is advisory and does not call `models.resolve`, a classifier or a
  model. Auto-routing remains out of scope.
- `opencode models` only lists ids. Everything else comes from curated
  profiles, explicit overrides or an explicitly cached metadata source
  ([model_sources.md](model_sources.md)). The graph never fetches a cache.
- Cached metadata can be stale; `sources` reports age and staleness, and
  `--no-sources` returns to the curated-only view.
- The graph is bounded by node and edge counts; very large catalogs are
  truncated with a reported count.
- The toolchain module is not present yet. `tool_fit` deliberately accepts
  plain dictionaries so it can integrate later without a dependency.

## Tests

```bash
PYTHONPATH=src python -m pytest -q tests/test_model_graph.py \
  tests/test_model_sources.py tests/test_models.py
ruff check src tests
```

Tests inject the discovery runner or patch `default_runner`; no test runs the
real `opencode` CLI, contacts a provider or calls a model. They cover profile
matching and overrides, missing metadata, distance symmetry/coverage, bounded
edges and deterministic neighbours, hard filters, task profiles, tool fit,
unknown/unavailable reporting, cache adapters/import/sync and CLI JSON/text
shapes.
