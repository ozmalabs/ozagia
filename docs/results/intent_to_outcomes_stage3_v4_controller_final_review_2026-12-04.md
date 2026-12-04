# Stage 3 v4 controller final review

Date: 2026-12-04. Verdict: **approve one guarded local HyperQwen v4 run** at the exact source hashes below, using the user's existing local-Qwen authorization, `--live`, `OZAGIA_EVAL_LIVE=1`, and a recorded approval reference.

This is limited to the reviewed local HyperQwen study. It does not authorize hosted-model calls, cloud provisioning, or other external effects. No v4 registration, operational journal write, or model request had occurred at review time.

## Independent verification

- The independent Sol review ran `tests/test_eval_resumption.py`: **60 passed**.
- Scoped Ruff and `git diff --check` passed.
- Synthetic canonical-journal fixtures cover changed, missing, and symlinked registered prompts; stale-source closures; exact-case binding corruption; duplicate closure idempotency; post-transport persistence failure; finish-before-skip recovery without redispatch; exact outgoing prompt/system/settings/treatment snapshots; closed Case A followed by Case B dispatch, independent review and runtime binding; terminal packet release; score embargo; canonical scoring; and delayed condition-key release.
- Changed, missing, and symlinked prompt closures were independently exercised through packet release, scoring, and condition-key release at an aligned project root. A forged stale-source proof with a recomputed record hash is rejected during replay. Generic second-arm failure evidence cannot release a packet.
- The local-only authenticated HyperQwen model-list preflight passed for `qwen3.8-27b` at `127.0.0.1:18020`; this did not request a completion.

## Exact reviewed hashes

```text
src/ozagia/core/outcomes/records.py
525ec32d96b97144ee44498d48b35ab40829b75057ec697a4aaa6c7b2fbaed82

src/ozagia/core/outcomes/state.py
80f2ebdcf9ed8f1f8012bbf5b82545750e97eb78508bc83afbe5c590cb9be09f

src/ozagia/core/outcomes/store.py
66f25eef94e5f0d75f8b0ab57218952df2b6611afdbc55f768eef0af35cb0936

src/ozagia/core/outcomes/study_protocol_v4.py
5a2d58ec51feadc16b143c46fb1aa6d20638cf33852efd34e1f1cf13ad663db2

src/ozagia/eval/resumption.py
1820afa475ddc198bdfdc7d30cef59a03f43b59e6a738a74762578d0c9a5584f

tests/test_eval_resumption.py
7c4886de1a3a653a64ec43b6a8a0c0c2572822c2d30e8ab88da141992bfabe72

docs/results/intent_to_outcomes_stage3_v4/SHA256SUMS.txt
7a6c893eb6661daee234f7b56c6050cc9facf502603cb3d370cc4da6ae75cc80
```

The package-level design verdict is recorded separately in [the objective preclaim package review](intent_to_outcomes_stage3_v4_objective_preclaim_package_review_2026-12-04.md). Repository-wide pytest is being run independently; its result is not included in this focused controller verdict.
