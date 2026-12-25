# Read-only outcome preview for D5 and D6

The local pilot uses `ozagia.integrations.ozma.effect_preview.preview` for one
existing UTF-8 file. The caller selects an `OutcomeStore` for a known project,
checks read access to that journal and target, and supplies a checkpoint that
raises when policy, ownership or controls change. Keep the result inside that
project: target names and receipt identifiers can disclose project details.

The journal supplies the intent revision, running attempt, lease generation,
revocations and effect records. The edit transaction supplies the exact byte
encoding, including a UTF-8 BOM. The preview returns hashes and identifiers,
omitting source text, proposed contents and backup paths. A torn journal,
changed inputs, linked file or active control invalidates the preview.

| Status | Operator interpretation |
| --- | --- |
| `new` | No receipt for the computed or supplied key. Check blockers, including stale base or lease. |
| `recorded` | The receipt, requested edit and current bytes agree. Do not repeat the edit. |
| `drift` | The applied receipt does not match current or proposed bytes. Inspect subsequent changes. |
| `conflict` | The key belongs to another target, attempt, base or action. Resolve the conflict. |
| `reconcile` | An intended or uncertain effect needs explicit readback before another decision. |
| `terminal_failure` | The recorded effect failed or was reconciled as failed. Preserve its receipt. |

Even an empty blocker list grants no capability. This preview does not check
the operational issuer or authorize commit, recovery or dispatch. It does
not append, reconcile or repair a journal. G2 remains pending. A production
implementation still needs a Rust projection, authenticated source and
policy bindings, and a writer that enforces a fresh fence at the target.
