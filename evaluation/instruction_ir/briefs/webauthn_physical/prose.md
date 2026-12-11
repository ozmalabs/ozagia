# Brief: physical assurance with security keys (WebAuthn)

Owner: the project owner. Reviewer: the maintainer who signs off the security sections.
Branch `webauthn-physical`, worktree `.worktrees/webauthn-physical`. Leave everything
uncommitted. The supervisor makes the commit after review.

## Goal

Add the Physical assurance level. A person meets it by signing a change with a hardware
security key, checked with WebAuthn. The level works only when the optional library is
installed and the person has a registered key. When either is missing, the request is
refused with a reason that says what to fix. It is never downgraded to a lower level.

## Scope

You may write these files. New files are marked.

- `src/ozagia/core/webauthn.py` (new)
- `src/ozagia/core/cbor.py` (new)
- `tests/test_webauthn.py` (new)
- `docs/console.md`

You may read these files and must not change them:

- `src/ozagia/core/oidc.py`, which holds the pending challenges. You need its interface,
  but any change to it belongs to a later brief.
- `src/ozagia/console.py`, which routes requests. Wiring into the routes is not part of
  this brief.

Forbidden, with no exception:

- `src/ozagia/core/outcomes/**`
- `src/ozagia/core/capabilities.py`
- `web/e2e/**`

## Invariants

Physical is never downgraded. A missing key or a missing library refuses the request with a
reason. Nothing falls back to confirm.

A challenge is single use. It expires after 5 minutes. A consumed challenge cannot be used
again, even if the signature on it is valid.

The CBOR decoder accepts only the WebAuthn subset. It refuses indefinite lengths, tags,
floats, duplicate keys and trailing bytes.

The cryptography library is imported only inside the functions that verify signatures. The
module must import without it, so that the rest of the console still starts.

## Decisions

The owner decided that the relying party ID is the public host, and the origin of every
request must match it exactly. This is decision d1. It applies to criterion a1.

The owner decided that a key is enrolled only after a fresh sign-in, and that the grant for
enrolment is spent once, when the enrolment finishes. This is decision d2. It applies to
criteria a2 and a3.

The reviewer decided that removing a key needs a fresh sign-in for that key, and that every
removal is written to the audit log. This is decision d3. It applies to criterion a4.

The owner decided that a principal holds at most 16 keys. Decision d4 applies to criterion a5.

## Acceptance

Each criterion must hold before you report.

- Registration and assertion refuse an origin that does not match exactly. The test
  `tests/test_webauthn.py::test_origin_must_match` shows it.
- A key is enrolled only after a fresh sign-in. The test
  `tests/test_webauthn.py::test_enrol_needs_sign_in` shows it.
- A consumed challenge cannot be used again. The check `c1` must pass.
- Removing a key is audited. The test `tests/test_webauthn.py::test_remove_is_audited`
  shows it.
- A principal cannot register a seventeenth key. The check `c1` must pass.

## Checks

These must pass before you report:

- `.venv/bin/python -m pytest -q tests/test_webauthn.py`
- `.venv/bin/ruff check src tests`

## Open question

Whether to build the optional command-line tool for listing and removing keys is open. Do
not build it in this brief.

## Background

Physical is the top of the assurance ladder. Confirm is a click, and reauthenticate is a
fresh sign-in. Physical adds a signature that only the key can make. Because the signature
is bound to the digest of the change, a challenge issued for one change cannot approve a
different one. The binding digest is computed in the console and is not part of this brief.

The earlier reviews found two problems that this brief must prevent. A fallback to confirm
looked like success in the audit log. A challenge could be replayed after its first use. Both
are refused in the code and checked in the tests.

Keep the store private. Its files are owner-only, written atomically, and the store refuses a
symbolic link. A store that cannot be read is treated as a failure, and the request fails
closed. Do not add a dependency beyond the optional `site` extra, which already names
`cryptography`.

## Reporting

Your report should list the files you created or changed, the output of the checks with their
last lines, and any place where you had to choose behaviour the brief did not state.
