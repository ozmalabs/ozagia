# Atlas linked delivery: local CI

Opening the disposable Atlas delivery runs `test_parser.py::test_name` once before
review. The existing **Review source diff** detail shows the result, Forge check
point and evidence. The test asserts that `identifier("a1")` succeeds.

The host verifies the Pack at the proposed generation and requires exactly the
two native byte resources, their paths, regular file modes and complete known
contents. It compares the Pack with literals in the host. Only those trusted
literals enter the child interpreter. The child uses an empty temporary working
directory, empty environment, closed stdin, isolated Python with site and bytecode
writes disabled, a cleared import path and an audit hook rejecting file opens,
socket operations and process launches. The parent enforces a five-second timeout.
These precautions apply to the fixed demo only; they do not provide an OS sandbox
for untrusted code. No checkout, network service or installed test runner is needed.

Success requires a zero exit, empty stderr and the exact test result on stdout.
The host rechecks the Pack before recording the generation, result and SHA-256
digests of parser, test and harness in Forge. Delivery actions including publication
confirmation revalidate the candidate and compare the current Forge check with the
original record. An integration receipt must reference that check point. A later
check with copied evidence also stops the flow. This binding is local to the
disposable delivery controller; it is not a signed CI attestation.

Run `.venv/bin/python -m pytest -q tests/test_native_delivery_check.py tests/test_native_delivery.py tests/test_native_forge.py`.
