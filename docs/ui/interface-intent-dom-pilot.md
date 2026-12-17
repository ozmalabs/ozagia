# O2 interface-intent DOM pilot

Candidate implementation copied from `codex/ozagia-o2-dom-intent` commit
`d131481aa51e826c0fd10ecf808eb32b0fcbdba4` into the O3 aperture worktree. The
Svelte component is mounted in jsdom and a dedicated local Firefox page; it is
not imported by an application route or production entrypoint, and no
generated console assets are changed. This is interface-intent pilot evidence,
not a Rust/host integration or qualification claim.

`InterfaceIntentAdapter` projects owner-authorized pending operations with
opaque row IDs held in an instance/scope/generation-local map. Patches require
the exact base revision and binding generation and validate before replacing
the projected list. Revocation clears visible values and invalidates old
events. Selection and rendering have no owner effects. The only operation
call is the explicit confirmation control; the injected `OperationOwner`
remains responsible for fresh authorization, execution, journaling and
idempotency.

The test owner distinguishes a lost acknowledgement after an effect from a
reply lost before the recipient effect. In either case, a second confirmation
is blocked until reconciliation. A committed result remains one effect; an
absent result can be retried only with the same operation identity and the
same binding revision/scope. A late reply cannot restore a revoked DOM view.

## Decision record

- **Recipient outcome:** a matching owner receipt is completion; transport
  failure is unknown until the owner journal is checked. An absent effect is
  reported separately from an effect whose acknowledgement was lost.
- **Contribution:** the slice adds stable DOM bindings and explicit typed
  intent. It does not add authority, state ownership or an execution path.
- **Alternative cost:** retaining the current Svelte/Python owner has the
  lowest immediate migration and cutover cost because it is already deployed.
  This pilot measures neither delivery cost nor user benefit, so it supports
  contract evaluation only and does not justify routing production through the
  new adapter.

## Evidence and limits

The source commit reports `npm run check` with zero warnings, all 309 web tests
passing (including four interface-intent cases), and four dedicated Firefox
1509 headless browser cases on Node 20.5.1. The implementation files in this
worktree are byte-identical to that source commit. This worktree has no
`web/node_modules`, so those checks have not been rerun here:

```sh
web/node_modules/.bin/playwright test --config web/interface-intent.playwright.config.cjs
```

Machine-readable trace `web/fixtures/interface-intent-dom.v1.json` has
SHA-256 `8c4b692a2a3c419a31c7bff07f5ab70983afa26027833f10d2c5da2ca23fe429`.

The web dependencies were reused from the adjacent local checkout because the
pinned `zimmerframe` tarball was missing from the offline npm cache; the
Firefox binary was already cached. No network access was used. These browser
tests exercise the dedicated fake-owner page. The real Python owner adapter,
real host event source wiring, captured T2/T3 cross-runtime traces, independent
review, A4, packaging and rollback remain unverified. No production route,
authority or effect was changed.
