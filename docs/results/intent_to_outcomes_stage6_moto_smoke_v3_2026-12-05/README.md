# Stage 6 Moto EC2 lifecycle smoke

This is a historical Moto-only report. At the time of this run, the official
AWS Emulator had not been located at a runtime endpoint. It was subsequently
downloaded and exercised in the [AWS Emulator EC2 smoke](../intent_to_outcomes_stage6_aws_emulator_smoke_2026-12-05/README.md).
The Moto evidence below remains valid for Moto 5.2.6; it is not the current
emulator coverage summary.

This is **local emulator evidence only**. Moto Server 5.2.6 exposed the EC2
API at loopback `127.0.0.1:5017`; boto3 1.44.19 used placeholder emulator
credentials. No request reached AWS.

The run launched one `t3.micro` in a private test subnet with the requested
security group and no public IP. A wrapper dropped the first `RunInstances`
response after Moto accepted the create. The adapter's tag lookup adopted the
single existing instance, with exactly one create call. It observed zero work,
confirmed stop, terminated the instance, recorded all three receipts, and
released its logical slot. A separate enrolled-host claim remained active.
The emulator was stopped after the run.

Receipt refs are `or-00000004-10f303e7000b` (create),
`or-00000007-70d83cb8f230` (drain), and
`or-00000008-40d204e27a1b` (release). The canonical journal contains nine
records and replays with state `current`; its SHA-256 is recorded in
`report.json`.

Measured local timings were 0.029802 seconds for the provision call and
0.044398 seconds from zero-work observation through the drain call. They are
emulator method timings, not cloud startup or billed idle time. Moto models no
AWS charges or credits. Live AWS, the user's separately mentioned full
emulator, real shared-pool return, cloud cost, and provider teardown remain
untested. **This run does not close Stage 6.**

See [machine-readable report](report.json) and [canonical outcomes journal](state/journal.jsonl).
