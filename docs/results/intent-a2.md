# A2 · Shadow routing and read-only preview

**Status:** focused offline implementation. `core.intent_routing.resolve_shadow` consumes A1 `EffectivePolicy` and immutable `CatalogSnapshot` facts. It only proposes a route; it has no dispatch/reservation interface. `intent_preview.preview` is a JSON-in/JSON-out CLI helper (`python -m ozagia.intent_preview SNAPSHOT`).

## API and replay

- `Deployment` and `CatalogSnapshot` carry identity, explicit locality, availability, capabilities, latency and revision. Unknown locality/availability cannot qualify.
- `resolve_shadow(task, policy, catalog, evidence=None, pin=None, required_capability=None)` reuses fresh sufficient evidence without inference, honors an exact pin without fallback, and returns generic rejection reasons. `RouteDecision` includes route, selected deployment only, reason, count, snapshot revision and predicted calls.
- `catalog_from_models` adapts the existing `core.models.Catalog` records without inventing availability/capability/locality evidence. Its source catalog has no native revision, so caller must supply one.
- CLI accepts already-normalized policy rules and frozen resource facts; it neither loads settings nor performs discovery. Thus it cannot accidentally invoke a model or probe a network.
- `replay_case` provides an A0 scenario adapter. A0's reviewer has `local=false`, `available=false`; under host-only it correctly blocks. Expected effects (candidate preservation, tests, review, approval) remain obligations, not actions.

Focused tests exercise evidence reuse, local candidate route, unavailable reviewer, exact pin, remote pin rejection, unknown facts, conflict, deterministic blocked result and hidden-name redaction.

## Gaps for A3/U3

1. The SDK delta snapshot/resolver is a separate resource/mesh contract; no verified adapter currently maps its actual `resource.read` response into these deployment facts. `inference_mesh`'s host-owned database and authorization/read path should be the integration point; do not treat this preview as SDK permission or dispatch.
2. `core.models.Catalog` is discovery/configuration, not a full resource catalog: no snapshot revision, reliable availability beyond discovery status, locality beyond declaration, or capability evidence. The adapter is intentionally conservative. Real A0-style records remain synthetic until owner supplies authenticated snapshots.
3. End-to-end host-only locality (context, tools, workers, logs, fallback), reviewer independence, reservation/budget, consent and dispatch revalidation are unproved. A3 must add those admission/recovery gates; U3 must compare traces across hosts and use SDK semantics.
4. No production entry point/script was registered: direct module invocation is read-only; packaging decision belongs to integration review.

No live calls, writes, commits or full regression were performed. Full regression remains pending as requested.
