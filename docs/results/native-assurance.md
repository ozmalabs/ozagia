# F · Disposable decision assurance (cycle 17)

`tests/test_native_assurance.py` uses the loopback console, test OIDC issuer,
temporary project and existing native `DecisionOwner` and `Workspace`. The
console handles the sign-in challenge and callback. Native review receives
the resulting session. All grants, policies, credentials and outcome records
are confined to test fixtures.

## Native rejection with OIDC reauthentication

* The initial session cannot open review. Reauthentication rotates the
  session; the previous cookie returns 401. An independent sign-in for the
  same principal cannot use the grant. The approval preview has a different
  digest and no ready grant.
* The challenged session reviews the rejection digest and confirms once.
  The audit records one 201 with that digest and grant use. The grant is
  spent. Journal lookup verifies the same principal's single rejection and
  zero attempts, including after a second read.
* Three tests intervene after native revalidation and durable reservation,
  immediately before sending the unchanged HTTP request. Expiring the grant
  or revoking project access returns 403. Changing the policy version while
  retaining the reauthentication requirement changes the digest and returns
  409. A test connection observes the actual responses because the native
  controller reports an unverified submission as `unknown`. Project revocation
  returned no decision-route audit row in this run. Each case sends one POST;
  checking the journal again preserves `unknown`, with byte-identical outcome
  journal, zero decisions and zero attempts.

## Physical assurance boundary

Native review refuses a physical requirement even with an enrolled key.
The console API handles the remaining steps using the existing software
authenticator. Each case starts with a signed assertion for rejection.
An expired challenge, a switch to the approval binding, and removal of the
last key by a separately reauthenticated session each return 403. The
respective errors are `webauthn_challenge_missing`,
`webauthn_challenge_mismatch` and `no_security_key`. The original session
remains signed in after removal. No outcome bytes change or work starts.
Both expiry tests shorten the relevant fixture TTL after issuance.

## Remaining evidence

This exercises one trusted host with synthetic identities and software keys.
Native challenge initiation, browser or hardware interaction, an approved
tenant and its revocation propagation remain unverified here. F still needs
independently administered machines, a network partition with old and legacy
writers, and recovery through read-only rollback under deployment controls.

## Verification

29 passed, including all seven new cases. Three opt-in cases skipped (one
SDK/Qt and two Chromium). Scoped Ruff passed.

```sh
.venv/bin/python -m pytest -q -rs tests/test_native_assurance.py tests/test_native_decision_owner.py tests/test_native_oidc.py
.venv/bin/ruff check tests/test_native_assurance.py
```
