# Native workspace · sixth integration run

[Build and launch](native-workspace.md) · [Roadmap](../plans/2026-12-24_native_intent_workspace.md) · [Previous checkpoint](native-workspace-fifth.md)

## Try the new workflows

* **Projects → Saved views and filters**. Group by priority, filter by text and blocker status, then save the view under a name. Restore it after changing a task to see current results. Each demo project retains up to 32 views during the session. The workspace quick filter is separate. [Project details](native-projects.md).
* **Sessions → Inspect parser regression · issue 100 → Fork session**. Edit the new request, review the parent ID and up to three filtered transcript excerpts, then confirm. The new service session requires fresh consent. The parent history stays unchanged. The child receives text context only; there is no execution checkpoint transfer. [Session limits and recovery](native-sessions.md).

![Fork review on Qt](../ui/preview/native-fork.png)

* **Linked delivery → Local releases** appears after [both approvals, integration and publication](native-workspace-fourth.md). Enter `v1.2.3`, inspect the commit, Pack digest, generation, reviewers, check and integration receipt, then confirm the annotated tag. Return to the list and select the tag to verify the receipt again. Version components are decimal integers up to six digits with no leading zeros. The demo caps the list at 32 tags.

![Verified local tag on Qt](../ui/preview/native-release.png)

The release owner checks the published commit against the integrated Pack and live grants. It verifies `main` and creates the tag in one local Git ref transaction. It refuses a conflicting version and reconciles an identical tag after a lost response. Preview can materialize Git objects in the temporary repository; only confirmation advances a ref. The receipt records a synthetic check. There is no remote release, signing, build execution or upload. Exiting the demo removes the repository.

## Verification

The [authenticated decision drill](native-decision-owner.md) now reserves one submission in private local storage before sending it. After process termination, a fresh sign-in can verify the exact journal receipt. If the process died before sending, the outcome remains unknown and the owner refuses to retry. The marker contains no session cookie, CSRF value or review text. This relies on trusted local POSIX state.

The [combined native selection](native-workspace-fourth.md) passed **271 tests in 135.70 seconds**, with Qt, Orca, Rust, Pyright and offline rollback enabled. The clean wheel drill rendered all eight sections and exercised a saved view, a fork with tool denial and a local tag through the installed Qt host. Run `.venv/bin/python scripts/native_install_drill.py --sdk ../ozma-sdk-coherence` with Git, Qt, Xvfb and the offline dependencies available. This is a targeted selection, not a full repository run.

`node scripts/native_browser_trace.cjs` passed 88 interactions and 34 accessibility and reflow checks on Firefox 146.0.1. These included saving and restoring a filtered board, forking a session and denying its tool request, and creating and reopening a release. The decision trace recorded one decision and zero attempts and rejected a stale event.

U4 remains closed. Local inspection stays read-only. Production authentication, distributed exclusion, online collaboration and representative user trials remain open.
