# Stage 6 AWS Emulator EC2 adapter

**Status: EC2 lifecycle exercised against AWS Emulator 1.0.1046; live AWS exit evidence remains open.**

`src/ozagia/integrations/outcomes/aws_ec2_emulator.py` is a boto3-backed EC2
adapter for loopback emulators. It rejects non-loopback endpoints. For the
official AWS Emulator's HTTPS endpoint it loads the per-run SigV4 credentials
and CA bundle from `~/.aws/emulator/<port>/`; for an HTTP local emulator such
as Moto it uses placeholder credentials. It records lifecycle receipts in the
canonical outcomes journal, checks for existing tagged instances before
creating, reconciles ambiguous creates by ownership tags, checks the private
subnet/security-group configuration, and holds the capacity reservation until
stop and termination are confirmed. On recovery after a release receipt, it
requires fresh-session zero-work observation and re-establishes the capacity
drain fence before releasing the logical slot.

The official AWS Emulator v1.0.1046 Debian package was downloaded and its
signature verified with AWS's published SSM Publishing key fingerprint
`98BC F336 A3BE 53B7 34E9 67C5 2E5B F49B D940 F624`. It was unpacked under
`/tmp` rather than installed system-wide, run on HTTPS loopback with generated
credentials, and started with telemetry disabled. The SDK helper completed a
signed `DescribeInstances` request. See the [retained EC2 smoke and canonical
journal](../intent_to_outcomes_stage6_aws_emulator_smoke_2026-12-05/README.md).

During that run, AWS Emulator returned a terminated instance without network
interfaces. The adapter initially rejected that response; the release receipt
had been journaled, but capacity remained reserved. The adapter now accepts
the immutable tagged instance identity when terminated responses omit detached
interfaces, while still checking network settings before termination. A fresh
observer session recorded zero work, re-established the drain fence, and
released the slot. The prior Moto duplicate-create and cleanup record remains
available [here](../intent_to_outcomes_stage6_moto_smoke_v2_2026-12-05/README.md).

This is emulator evidence, not AWS cloud evidence. The run did not execute a
task workload on the instance. No AWS resource was deployed; real AWS costs,
credits, billable startup/idle time, live shared-pool return, and cloud teardown
remain unproven. Stage 6 remains open.

Install the Python SDK with `pip install 'ozagia[aws]'`. The official emulator
is distributed separately by AWS. Moto Server can be installed for an
EC2-compatible local alternative with `pip install 'ozagia[aws-moto]'`.
