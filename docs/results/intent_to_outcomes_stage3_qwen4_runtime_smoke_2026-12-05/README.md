# Stage 3 Qwen4 runtime compatibility smoke · 2026-12-05

This is an unregistered, tools-off transport smoke. It does not exercise a
Stage 3 task, modify a project, write the canonical outcomes journal, count as
a protocol review, or authorize registration/dispatch. Credentials were read
from the existing local key file in process; the key was not printed or saved.

The endpoint preflight listed `qwen4-35b-a3b`. The smoke sent
`chat_template_kwargs={"enable_thinking": false}` through the native text
session, then through `NativeDriver.run_text`. The latter finished with an
explicit `stop`, two output tokens, and text `OK`. Its logged request-body
SHA-256 is `745ae5b410aaaa845757581066d795ec337dad409a8477ae0d10da04756da487`.

The first one-token attempt received `finish_reason="length"`; the study
transport rejected it as an incomplete response. A separate 16-token smoke
then stopped normally. The final `NativeDriver` path preflighted locally and
also stopped normally. All requests and summaries are under `artifacts/native/`.

The Qwen4 v5 package remains `proposed_not_registered`, live dispatch remains
disabled, and the current exact-hash independent review is still required.
