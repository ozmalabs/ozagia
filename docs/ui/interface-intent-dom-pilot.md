# O2 interface-intent DOM pilot

Candidate implementation on `codex/ozagia-o2-dom-intent`, based on
`f7e63aa839182d5519f0f7d306aecbca482d8383`. The Svelte component is mounted
in jsdom and a dedicated local Firefox page; it is not imported by an
application route or production entrypoint, and no generated console assets
are changed.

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

`npm run check` passes with zero warnings; all 309 web tests pass, including
four interface-intent cases. The isolated Playwright run passes two Firefox
1509 headless browser cases on Node 20.5.1:

```sh
web/node_modules/.bin/playwright test --config web/interface-intent.playwright.config.cjs
```

Machine-readable trace `web/fixtures/interface-intent-dom.v1.json` has
SHA-256 `61441e6c0d9bce3a8f222e1112522838a098d62435032a6fcb1748a89aae6c71`.

The web dependencies were reused from the adjacent local checkout because the
pinned `zimmerframe` tarball was missing from the offline npm cache; the
Firefox binary was already cached. No network access was used. These browser
tests exercise the dedicated fake-owner page. The real Python owner adapter,
captured T2/T3 cross-runtime traces, browser permission/focus/property/DOM/
reconnect invalidation sources, independent review, A4, packaging and rollback
remain unverified. No production route, authority or effect was changed.
