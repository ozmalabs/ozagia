# Native workspace · seventeenth integration run

[Launch instructions](native-workspace.md) · [Release dependencies](../plans/native-remaining.md) · [Previous run](native-workspace-sixteenth.md)

## Persistent chat and model controls

![Two completed turns in the native Qt workspace](../ui/preview/native-chat.png)

With a trusted local Ollama service and an installed `gemma3:4b`:

```sh
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.native_chat --live --model gemma3:4b --state-dir "$HOME/.ozagia-example-chat"
OZAGIA_EVAL_LIVE=1 .venv/bin/python -m ozagia.native_models --live --qt
```

The [chat command](native-chat-owner.md) saves questions and answers in plaintext in a private directory. Review the message, exact included history and reservation before confirming. The UI can reuse up to four turns within a 1,536-byte content limit. A 16,384-unit conversation budget persists across launches. Unknown outcomes hold 2,176 units and block further sends. A test killed a child process at the simulated dispatch boundary and verified the new owner refused replay.

In the live Qt run, the first message asked the model to remember 37. The response was `37` (22 input, 4 output). After closing the ledger and reopening it with a fresh controller, the second message asked the model to add five without restating the number. It answered `42` (51 input, 4 output). Total reported usage was 81 tokens. This was a temporary conversation with synthetic text.

The [model console](native-models.md) offers a five-minute load or unload with fresh inventory and residency checks. The first live unload returned an uncertain result. After adding bounded readback for delayed residency changes, Qt verified both operations on an isolated Ollama 0.19.0 daemon using a temporary model copy. The normal `--ollama` inspection stays read-only.

## Linked delivery

The [Atlas check](native-delivery-check.md) verifies the exact two-file candidate and runs the known test literals in a child interpreter. Inspect the check via **Review source diff**. The [HTTPS recovery drill](native-delivery-remote.md) kills the host before sending or after remote advancement, then reconstructs the remote controller from private files under the same account. The rehearsal uses temporary repositories and loopback identities.

After publishing locally and creating a tag, choose **Sign release evidence**. Confirmation rechecks the tag, publication and grants. The disposable Ed25519 key signs a canonical release record covering the commit, tag, Pack digest, generation, integration, reviewers, publisher and check. Returning to the version verifies the signature again. The signature and key exist only for the workspace lifetime. This leaves Git refs unchanged and gives no externally trusted release signature.

## Other qualification work

* [Assurance](native-assurance.md): loopback OIDC reauthentication and single-use grants; expiry, changed policy and revoked access stopped decisions. Physical challenge tests use a software authenticator.
* [Managed startup](native-managed.md): a signed Linux runtime opened Qt under a separate namespace UID. Modified libraries, a bad signature and downgrade were refused. Keys and machine policy were temporary.
* [Worker feed](native-stream-cycle17.md): 180 rounds and 468 durable writes, 185.74 ms p95 to all draining readers, 63.42 ms revocation. These figures exclude Qt rendering and measure approximately 40 seconds of active pressure.
* [Trial kit](native-trial-kit.md): seeded schedules, blank observations and validation for five paired comparisons. No participant observations were collected.
* [Session recovery](native-session-host.md): a replacement application recovered a sandbox checkpoint after SIGKILL. It refused old authorization and changed input, then resumed the unchanged ledger with fresh consent.

## Verification

On 25 December the full repository suite at `d87b8e7e` completed in 28 minutes
29 seconds: **11,523 passed, 91 skipped, zero failures or errors**. The 30
warnings comprised four unregistered `runs_default` marks and 26 warnings
about forking a multithreaded Python process. The first run exposed a stale
repository overview and delivery setup failures during concurrent development.
The delivery failures did not recur. After regenerating the overview and
allowing more setup time in the lint deadline test, the final run used:

```sh
PATH="$PWD/.venv/bin:$PATH" PYTHONPATH=.:src:tests .venv/bin/python -m pytest -q --tb=short --show-capture=no
```

The native and project-owner selection passed 773 tests in 285.23 seconds. A subsequent overlapping selection passed 109 tests including assurance, local CI, release signing, trial tooling and both model workflows. Additional owner checks covered conflicting usage fields and process death. The offline installed wheel exposed both new commands and rendered all eight Qt sections.

Firefox 146.0.1 and Chromium headless shell 159.0.8154.6 each completed 211 interactions and 70 accessibility and reflow checks. Both signed and reopened the release evidence, refused a stale selection and recorded one decision and zero attempts. These are offline browser realizations. The [previous run](native-workspace-sixteenth.md) includes the explicit Chromium executable selection.

U4 remains blocked. Production use needs independently administered infrastructure, identity and signing custody, supported worker and provider qualification, reference-machine measurements, representative users and release-owner authorization.
