# Native workspace · tenth integration run

[Launch instructions](native-workspace.md) · [Previous run](native-workspace-ninth.md) · [Roadmap](../plans/2026-12-24_native_intent_workspace.md)

## Project notifications and session monitoring

Use **Projects → Project notifications → Subscriptions** to mute or restore categories. By default these choices and read marks last for the session. To save them on a trusted local workstation, create a dedicated private directory outside registered repositories and their state directories. Supply the actual registry path and project ID:

```sh
mkdir -m 700 "$HOME/.ozagia-inbox"
ozagia-workspace --root REGISTRY --project ID --section projects \
  --notification-preferences "$HOME/.ozagia-inbox"
```

Only the [private preferences file](native-notifications.md) changes. The project journal remains read-only. The list shows up to 50 subscribed events; the private file retains up to 50 recent read marks per category. Reopen after a conflicting preference update. The unread-only filter resets on launch.

![Notification category controls in the disposable Qt demo](../ui/preview/native-subscriptions.png)

Choose **Watch notifications** in a local inbox or **Watch session** in a local session history opened with `--agent-service SOCKET`. Qt checks every two seconds while the corresponding list or history is visible. Session monitoring stays on the selected session and uses the bridge's status and local record reads. It never resumes execution. The inbox checks journal metadata before rereading the journal. Opening detail pauses checks; returning to the watched list resumes them. Terminal users can request a check with `r`. These are foreground checks, with no desktop push service. A slow service or journal can delay input.

## Shared review and packaging

**Changes → Shared review rehearsal** now routes reviewer and integrator actions through [authenticated loopback RPC](native-forge-transport.md). Reopening an identity reads the same ledger. If a vote reply is lost, check the recorded votes before retrying. The host still opens the local diff files, and authoring and fixture checks stay local. Identities are selectable examples. No remote endpoint, production login or cross-machine isolation is provided.

The [Linux runtime helper](native-runtime.md) packages trusted Qt host and resolver outputs for offline transfer. A clean wheel ran the original, relocated and restored runtime with the same Qt refresh result. Tampered archive and resolver bytes were refused. The test covered one Linux x86-64 system and two installations of the same build. The user must obtain the manifest digest independently. No runtime binary or release is published here.

## Verification

The [combined selection](native-workspace-eighth.md#verification) passed 410 tests in 140.58 seconds. A separate 37-test selection covered the final connection cleanup and preference validation changes, including a lost vote response. The counts overlap. Firefox 146.0.1 exercised 178 events and 48 accessibility and reflow checks, including muting and restoring comments, two reviewers, a resolved thread and verified Pack integration. The decision trace rejected a stale activation and recorded one decision and zero attempts. U4 production qualification remains open.
