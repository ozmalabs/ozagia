# Ozagia split scheduler qualification

Live run: one inference slot, one verifier slot, Bigville base `3c36e136318e157206d02113ebc658cfd5117ccc`, native intent `intent-76c76aa28b9de397`. A validates completion outcomes, independent B validates source identities, and C validates completion turns and requires A. The evidence below is from the final no-retry run.

| Chronological observation | Unix time (ms) |
| --- | ---: |
| A's detached verifier starts | 1796782848912 |
| B starts its local Qwen turn | 1796782850726 |
| B's Qwen turn finishes | 1796782879673 |
| Controller is killed (`SIGKILL`); B is already parked | 1796782881045 |
| A's same verifier writes its pass receipt | 1796782887168 |
| Replacement controller accepts A's pass | 1796782887608 |
| B's verifier starts | 1796782887902 |
| C is admitted (395 ms after A's pass is accepted) | 1796782888003 |

Both restart snapshots show A's verifier still running with start time `1796782848912`. Both show the same A and B attempt IDs and no C attempt. The journal has exactly three `project.runner.verifier-dispatch` events (sequence numbers 11, 19, 27) and one successful generation per task. No abandoned generation was replayed. The milestone succeeded separately from its three task attempts.

| Task | Attempt | Raw checkout SHA-256 |
| --- | --- | --- |
| A | `attempt-fb22e0610f0c11be` | `5a84fc3baba5bfbcb10baee6ad85c097e91ec1f7c4a8e6fc657926334b96c057` |
| B | `attempt-f5b631eefe2f4bd4` | `67a670486bdd1dddd1e099d277ea90f4caaf526ad392292c780f9e5fce325030` |
| C | `attempt-035829cffed752b9` | `d18de8b7e79e92b0020a0cb5861e7d0f098aaa2cd00073be606d43202f99e88e` |

All three distinct candidates passed 102 focused Bigville tests and their independent acceptance checks. The evidence checker recomputed the raw checkout, binary delta, and log hashes, and matched each executable digest to the approved policy. The network-isolated workers made 21 successful requests through the fixed local relay to `llama-cpp/qwen4-35b-a3b`. Bigville `main` stayed at `84850d45bcd916e658751e52d62673208e1e2725`; its working-tree status and the original pilot's binary diff hash were unchanged. Candidate worktrees remain uncommitted. There was no push, merge, or deployment.

See [runner documentation](../unattended_project_runner.md#final-replay-with-executable-pinning) for separate model-turn, inference-slot, verifier-queue, verifier-runtime, and task wall times. The full local evidence is under `/tmp/opencode/bigville-split-final.J3gN0P/`. The SHA-256 of `verified-timeline.json` is `e07b4697daef194228ff957cb4f367bdd2baed4e5e03b4c19fa4afee0ab85ef8`; the native project export SHA-256 is `29191f50f4342d31ae8ac07c233361dbca203a35be89db235f95c3301337faf3`.

Independent reproduction without a live model:

```sh
env -u OZAGIA_STATE_DIR .venv/bin/python -m pytest -q \
  tests/test_split_project_runner.py::test_native_split_recovery_across_controller_sigkill \
  tests/test_split_project_runner.py::test_split_honors_multiple_slots_per_phase \
  tests/test_parked_verifier.py
```

The final targeted integration run passed 104 Ozagia tests; Ruff passed for all changed Python files. The additional `test_split_resumes_between_evidence_and_attempt_finish` test interrupts the controller after recording evidence but before finishing the attempt. The replacement reuses the same evidence, does not relaunch verification, and unlocks the dependent only after finishing the original attempt. The final test transcript is `ozagia-tests-final.txt`, with its own `FINAL_TEST_SHA256.txt`.

## Two inference slots, one verifier slot

After the local Qwen upgrade, a fresh run used two inference slots, one verifier
slot, and separate candidate worktrees, writable homes, and caches. A and B's
model turns overlapped by **13.601 s**. The local backend journal independently
shows requests on slots 1 and 2 processing simultaneously for **2.124 s**.
The run made 17 successful requests through the same fixed local Qwen relay.

B parked first and held the sole verifier slot. The controller was killed
after A had also parked. The replacement observed the same running B job and
the same A and B attempts, with no C attempt. Verifier execution windows did
not overlap, and the three launches were B, A, then C, exactly once each. C
was admitted 193 ms after A's verified pass. All three candidates passed 102
focused Bigville tests plus their acceptance checks in generation 1, and the
native milestone completed. The earlier two-slot run correctly failed A's
candidate for raising `KeyError` when an optional field was absent; it was
not counted as a delivered candidate.

| Task | Model turn | Inference slot | Verifier queue | Verifier | Task elapsed |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 16.711 s | 18.249 s | 3.268 s | 3.277 s | 24.794 s |
| B | 13.602 s | 15.229 s | 0.198 s | 5.642 s | 21.069 s |
| C | 8.999 s | 10.712 s | 0.590 s | 3.372 s | 14.674 s |

Artifacts: `/tmp/opencode/bigville-split-two.PF88Ns/` (`verified-timeline.json`,
`backend-overlap.json`, `at-kill.json`, `after-restart.json`,
`verified-native-project.json`, `relay-qualification.json`, and `SHA256SUMS.txt`).
The native intent was `intent-92d285cfadfe9e42`. This event sequence is extracted
from the checksummed timeline and restart snapshots:

| Event | Unix time (ms) | Native attempt |
| --- | ---: | --- |
| A starts inference | 1796785535694 | `attempt-db889fa6e321df63` |
| B starts inference | 1796785535695 | `attempt-1a39a6c277c2a77d` |
| B finishes inference | 1796785549296 | `attempt-1a39a6c277c2a77d` |
| B's verifier starts | 1796785549968 | `attempt-1a39a6c277c2a77d` |
| Controller killed with both candidates parked | 1796785552949 | — |
| B's reattached verifier finishes | 1796785555610 | `attempt-1a39a6c277c2a77d` |
| A's verifier starts | 1796785556040 | `attempt-db889fa6e321df63` |
| A's pass is accepted | 1796785559580 | `attempt-db889fa6e321df63` |
| C is admitted | 1796785559773 | `attempt-459f4c1eb6519992` |

The timeline SHA-256 is `50268fcf811e3b4e87724abffe3258660997fe21d747c2aed2dae0d793b4e637`;
the backend overlap SHA-256 is `02ed0d75e4c21ed7628a895308d0367d6c2c604edffc3c7f31e12092ee84c5ce`.
The final targeted suite passed 105 Ozagia tests, including an interruption
between durable dispatch and creation of the verifier claim. The replacement
records an unknown result rather than relaunching the job, and the dependent
remains locked. A separate 104-test native outcomes suite also passed. The
final test transcript is `ozagia-tests-final.txt`, with its own
`FINAL_TEST_SHA256.txt`. Bigville main and the original pilot patch were unchanged.

## Four inference slots, one verifier slot

The expanded live drill admitted four independent Bigville tasks (A, B, D, E)
and held dependent C behind A. Each candidate had its own worktree, writable
home, and cache. The four Ozagia model turns overlapped for 23.432 s. The local
backend journal independently showed simultaneous requests on slots 1–4 for
2.891 s (tasks 321, 327, 304, and 308, respectively).

E parked first and took the single verifier slot. Once all four candidates
were parked, the drill killed only the controller. The replacement observed
the same four attempt IDs and the same running E verifier, whose original
start time was 1796791910656 ms. The kill was at 1796791919587 ms, and C was
absent from both snapshots. The journal admitted C 96 ms after recording A's
pass. The automated capacity regression covers both 4+1 and 2+3 limits; the
targeted integration suite passed 106 tests and Ruff passed.

The verifier ran E, D, B, A, then C, once each and without overlapping jobs.
All five candidates passed 102 focused Bigville tests plus their individual
acceptance checks in generation 1. The milestone completed. All 29 model
requests went through the fixed local Qwen relay. The checker matched the
candidate bytes, deltas, logs, and verifier executable digests against the
recorded evidence. The base checkout and original pilot patch were unchanged;
nothing was pushed, merged, or deployed.

| Task | Model turn | Inference slot | Verifier queue | Verifier | Task elapsed |
| --- | ---: | ---: | ---: | ---: | ---: |
| A | 32.988 s | 42.101 s | 10.711 s | 3.248 s | 56.060 s |
| B | 31.849 s | 40.940 s | 8.090 s | 3.224 s | 52.254 s |
| D | 27.585 s | 36.593 s | 8.646 s | 3.259 s | 48.498 s |
| E | 23.433 s | 32.849 s | 0.353 s | 11.532 s | 44.734 s |
| C | 10.421 s | 26.383 s | 0.309 s | 3.271 s | 29.963 s |

Native intent: `intent-913ab271dd185f75`. Artifacts: `/tmp/opencode/bigville-split-four.aMoHsF/`.
`SHA256SUMS.txt` covers the native export, timings, restart snapshots, relay
trace, and backend slot evidence; `FINAL_TEST_SHA256.txt` covers the final
test transcript. Both manifests passed verification.
