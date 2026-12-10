# Stage 6 AWS Emulator EC2 smoke

The official AWS Emulator 1.0.1046 ran locally at `https://127.0.0.1:9297`
with generated SigV4 credentials and telemetry disabled. The downloaded Debian
package signature verified against AWS's published SSM Publishing key before
it was unpacked under `/tmp`; it was not installed system-wide. Boto3 1.44.19
successfully called EC2 `DescribeInstances` and completed the lifecycle below.

The run created a private test VPC, subnet, security group, and AMI record,
then launched one `t3.micro` with no public IP. A client wrapper dropped the
`RunInstances` response after success. The adapter adopted the one tagged
instance on lookup without a second create, observed zero work, stopped it,
confirmed termination, recorded all lifecycle receipts, and released its
logical capacity slot. A separate enrolled-host claim remained active.

Receipt record IDs for the reconciled second resource are
`or-00000013-03fe5a103d77` (create), `or-00000016-0c5b0e1a6b16` (drain), and
`or-00000017-bc48210029f7` (release). The same retained journal also records a
recovered first resource whose terminated-instance response omitted detached
network interfaces; a fresh session observed zero work and completed its
capacity release. All 18 records replay as `current`; `report.json` contains
the journal SHA-256 and both sets of lifecycle receipts.

Measured emulator method times were 15.046980 seconds for provision and
1.024262 seconds from zero-work observation through the drain call. They are
local emulator timings, not cloud startup or billed idle time. The run did not
execute a task workload on the instance. The emulator does not provide AWS
cost or credit evidence. No AWS cloud resources were created, and **Stage 6
remains open**.

See the [machine-readable report](report.json) and [canonical outcomes
journal](state/journal.jsonl). AWS documents the emulator's release-specific
service fidelity and limitations in its [user guide](https://docs.aws.amazon.com/emulator/latest/userguide/).
