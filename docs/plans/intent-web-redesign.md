# Ozagia intent to web redesign DAG

Scope: the authenticated disposable `/preview/` workspace. Keep the production root, credentials, owner permissions and Qt/terminal paths separate. The specialist found a 3,229 px, 28-button task and a slowdown hidden 1,686 px down an unrelated issue at 390 px. A typed, revision-bound rendering is the hypothesis under test.

```mermaid
flowchart LR
  R[Specialist walkthrough] --> N[Navigation and return state]
  R --> M[Meaning and view contract]
  N --> W[Web shell and recovery]
  M --> W
  M --> P[Performance comparison]
  M --> D[Decision and receipt]
  M --> A[Atlas and diff]
  W --> J[Journey tests]
  P --> J
  D --> J
  A --> J
  J --> X[Projects, sessions, code, changes, inference, settings]
  X --> B[Browser and native regression]
  B --> S[Isolated preview deployment]
  S --> U[Representative user trials]
```

| Gate | Acceptance |
|---|---|
| N / W | Preserve Cancel after typing, board tools during filter, direct return from lock detail and filterable decision queue. Use current handles only. Guard reset and draft loss. Distinguish expired, stale, busy, failed and unknown outcomes. |
| M | Project typed content next to Application and InterfaceIntent. Include it in the frame revision. Keep labels out of dispatch logic. Browser receives no private controller IDs. |
| P / D | One activation from examples to finding; two to lock detail. Compare actual durations, show uncertainty. State consequences before recording a rejection, preserve receipt. |
| A / X | Distinguish evidence, review, integration and publication. Inspect selectable source and return. Group related fields; keep tools separate from records and facts. |
| B / S | Firefox and Chromium, keyboard, 320–1440 CSS px, stale events, same-owner session isolation. Verify root unchanged and sign-in required. Roll back with the previous preview image. |
| U | Ten representative trials, keyboard and assistive technology included. Eight identify delay and uncertainty within 45 s, nine abandon a task safely within 60 s, eight explain test vs shipment within 90 s, nine find receipt and queue. Zero accidental decisions. No production rollout based only on automation. |

## Implementation checkpoint

`native_web.Preview` creates an isolated workspace with a direct performance destination. It projects `ozagia.web-view/1` inside the digest of the rendered view. The host checks the Application revision and InterfaceIntent controls. It receives handles only for the current frame. This companion presentation is Ozagia-specific; no SDK contract change is assumed. Qt and the terminal retain their existing view model. The browser service assets and browser checks are maintained separately in the setup repository, `services/ozagia-preview/`.

Firefox and Chromium headless shell exercised all eight sections at 320, 390, 768 and 1440 px. The test used disposable in-process state and intercepted assets. It covered decision cancellation, receipt, filter retention, keyboard draft discard, direct lock return, Atlas diff → test → diff, responsive overflow and injected error responses. These are scripted checks, not participant results. Explicit Back uses a fresh interaction. Browser Forward refreshes current state instead of replaying commands. Nested views without dedicated semantics retain a compact list fallback. Gate U is open.

[Home](../ui/preview/1440-home.png) · [Investigation](../ui/preview/390-finding.png) · [Atlas](../ui/preview/1440-issue.png) · [Confirmation](../ui/preview/390-confirm.png)
