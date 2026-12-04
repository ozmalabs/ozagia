# Stage 3 v4 treatment task-fit review

Date: 2026-12-04. Reviewer: independent Sol agent. Verdict: **pass for both
frozen Phase 2 cases**.

The reviewer inspected only the two frozen Phase 2 prompts, the return-card
and user-message assembly templates, and the exact pinned treatment procedure
(SHA-256 `d0e3f072020861e96617d6324d426c84c0158d524a077358ae64b0b2d3642590`).
The two prompt hashes are:

- CASE_A: `aeddb445af5287b676648f3e51d6d1b043a7ed2b2fb15f196639568bbc2739e4`
- CASE_B: `fa46e497f71eb3f9b1ae75e5f0c8fb3f539b3889b4f8466b5536726841b849fa`

The procedure uses the supplied return card and continuation. It assigns
journal-record and digest checks to the controller and does not require the
worker to access unavailable canonical state. For CASE_A, it preserves the
given kinematic definitions, units, and conventions while allowing the
cyclist constraint and stopping calculation; the prompt's rounding and
derivation requirements remain controlling. For CASE_B, it carries forward
the supplied velocity history and variable definitions needed for the area
and acceleration derivation. Missing, stale, or inconsistent supplied context
causes the worker to stop, while valid card fields permit the task to proceed.

No rubric, expected answer, journal, randomization order, model output, or
condition result was shown to the reviewer. This establishes treatment fit
only; it does not establish model performance or treatment benefit. The
canonical journal still requires a fresh, intent-scoped review record and
activation for each expertise arm before dispatch.
