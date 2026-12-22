# A1 · Offline intent and policy resolution

**Status:** implemented as a pure typed core API. `ozagia.core.intent_policy` has no model, network, filesystem, credential, or write dependency. Its output is a preview, not authorization or application of settings.

## API for A2

- `Provenance(kind, source, revision=None, note=None)` captures explicit, inherited, inferred, or unavailable source evidence.
- `IntentRule(key, value, kind, provenance, scope="project")` is the normalized constraint/preference atom. `kind` is mandatory or preference.
- `Intent(revision, scope, rules, confirmed=True, unresolved=())` represents a normalized proposal. Conversational interpretations must be marked unresolved until clarified and confirmed.
- `resolve_policy(rules)` returns deterministic `EffectivePolicy(values, conflicts, blocked)`. `get(key)` accesses a resolved value. Mandatory disagreement blocks, and equal-precedence preference ties are surfaced.
- `resolve_proposals(structured, conversational)` rejects unconfirmed/ambiguous inputs and returns the two effective policies for direct parity comparison.
- `settings_diff(base, proposed, owners=..., activation=...)` returns sorted `SettingChange` values and identifies proposed keys missing from the base. It never writes or guesses an owner.

Structured and conversational paths must normalize to the same `IntentRule` tuple; this module intentionally does not parse natural language. Unknown values and extra settings are not silently accepted as resolved policy.

## Checks and gaps

Focused coverage verifies conflict blocking, preference precedence/ties, provenance retention, confirmation gating, parity and stable effect-free settings preview. Mandatory constraints currently use exact-value compatibility; richer constraint intersections (ranges, destination sets, budgets) need typed domain-specific semantics before A2. Setting validation/authority and actual registry owners remain caller responsibilities. The resolver does not prove host locality, reviewer independence, dispatch admission, approval freshness or settings application. These remain release gates from A0.
