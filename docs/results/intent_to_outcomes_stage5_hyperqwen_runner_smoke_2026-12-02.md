# Stage 5 local HyperQwen inference-runner smoke

Date: 2026-12-02. This is an effect-free smoke of the supported one-shot
fallback runner against the local HyperQwen Qwen3.8 27B endpoint configured in
`src/ozagia/core/outcomes/inference.py` (`qwen3.8-27b`, loopback port 18020).
It used the documented private local API-key file; no key or authorization
header was printed or copied into the report.

The user had authorized local Qwen use for testing. The smoke also exercised
the runner's explicit `OZAGIA_EVAL_LIVE=1` and `live=True` checks, exact
approved-gate binding, quota reservation and one-request lifecycle. A
temporary journal under `/tmp` contained the intent, failed predecessor,
running attempt, approved inference gate and authorization; that temporary
store was removed when the command exited. No repository project was given to
the model, and the request exposed no tools.

Prompt: `Reply with exactly the single uppercase word PASS.` The request was
bounded to 100 input tokens, 32 output tokens and a 30-second deadline. The
runner returned `complete` with HTTP 200, recorded 90 total tokens, and saved
a 6-byte content-addressed proposal. Its SHA-256 is
`1f7b3813b0cc4dd262b184086f8e470c4f940879dc26f46a8a6904beb099ae3e`. The
response text is intentionally omitted. The temporary journal replay showed
zero evidence records and zero effects. The hard reservation remained
unsettled, as designed; a proposal receipt cannot finish the attempt or count
as validation evidence.

This is one successful local inference transport/receipt observation. It does
not verify proposal correctness, operator usefulness, attention/resumption
time, project-bound context behavior, partition recovery, or managed-worker
Home continuity. It does not satisfy Stage 3's real-work measurement or close
Stage 5.
