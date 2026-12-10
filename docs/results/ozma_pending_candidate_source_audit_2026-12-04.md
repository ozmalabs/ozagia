# Ozma pending task candidate source audit

Date: 2026-12-04  
Repository: `/applications/data/projects/ozma`  
Observed HEAD: `6f9d9aed08abff8d2bbae0f453c0e2e7043962c7`

This is a read-only static review of six pending legacy candidates against the
current Ozma checkout. It does not execute tests, establish task acceptance,
or modify the owner-local migration candidate files. Reviewer decisions and
Ozagia intent mappings remain unset. The legacy status is reference-only.

| Task | Current source evidence | Migration review status |
| --- | --- | --- |
| 242 — mesh integration tests use current API | `ozma-mesh/tests/integration_test.rs` uses `MeshNode::generate`, awaits `MeshManager::new`, and calls the current peer/handshake methods and error variants described by the implementation. | Static signal suggests the API-mismatch request may already be covered. The legacy request required `cargo test -p ozma-mesh`; that was not run, so build/runtime acceptance is open. |
| 257 — replay-window module docs | `ozma-crypto/src/replay.rs` begins with module docs saying “Sliding-window replay protection” and naming the controller counterpart. | Partial signal: module docs exist, but the top-level text does not itself explain the threat or how the configured window size is used. Keep the human disposition unset. |
| 298 — re-enable GraphQL unit tests | The mutation test now targets `graphql_api`; the three named files remain excluded in both controller test invocations in `.github/workflows/ci.yml`. | Open: CI does not run these files, and the current import/API compatibility of all three is unverified. No test execution or passing evidence is established. |
| 299 — re-enable Moonlight unit tests | Both named Moonlight test files still appear in `--ignore` arguments in both controller test invocations in `.github/workflows/ci.yml`. | Open: CI does not run these files. No test execution or passing evidence is established. |
| 300 — ignore controller runtime files | `.gitignore` contains a rule for `controller/wg_state.json`; `git check-ignore -v` confirms that named path matches it. | Partial source signal only. This does not establish that every runtime state file in the original request is ignored. Do not inspect or print runtime file contents. |
| 326 — release guide | `/applications/data/projects/ozma/docs/releasing.md` is absent at the observed checkout. | Open: requested guide is not present at the observed path. |

The six reviewed paths had no worktree changes at the observed HEAD. This
reduces ambiguity about the inspected source, but the audit remains a static
snapshot; a future checkout revision can change these findings. The overall
owner-local candidate list still contains 57 rows and remains review-only.

## Next review actions

1. Have the project owner classify each item as `continue`, `split`, `already
   covered`, `obsolete`, or `out of scope`.
2. For task 242, execute the requested crate test in the Ozma checkout before
   considering `already covered`.
3. For task 257, compare the module-level wording with the requested
   explanation of threat and window-size behavior.
4. For tasks 298 and 299, review the CI exclusions and execute the relevant
   test files in the project's supported environment before removing an
   exclusion or declaring the request satisfied.
5. For task 300, review the full list of runtime paths without opening
   credentials or state contents.
6. For task 326, confirm the release process with the project owner before
   writing a guide; absence at this path alone does not establish that the
   requested scope is still current.
