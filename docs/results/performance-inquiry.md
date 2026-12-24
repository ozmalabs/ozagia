# Why is my computer slow?

[DAG](../plans/performance-inquiry-dag.md) · [Native screenshot](../ui/preview/native-performance-inquiry.png) · [Critical path](ozmaspan-path.md) · [Pressure](ozmaspan-pressure.md) · [Trial](ozmaspan-trial.md)

From the installed development package, open **Linked delivery → Why is my computer slow?** for a labeled example. Or substitute `python -m ozagia.native_why` for the command below. Default presentation uses the existing native intent Qt host. `--terminal` uses the same navigation. `--json` serves machine callers. Supported questions are “Why is my computer slow?” and, for operation captures, “Why is this operation slow?”. No model or background collection is required.

```sh
ozagia-why 'Why is my computer slow?' --host --json
ozagia-why --demo --trial --json
ozagia-why --demo --studio ./new-studio-view
ozagia-why --measure-text README.md --environment local --save run1.json --json
ozagia-why --measure-text README.md --environment local --previous run1.json --save run2.json --json
ozagia-why --measure-text README.md --environment local --previous run2.json --save run3.json --json
ozagia-why --measure-text README.md --environment local --previous run3.json --save run4.json --json
ozagia-why --capture run4.json
```

Use trusted captures, authorized local files and fresh private destinations. A saved measurement contains the content digest, timings, graph and environment label. It omits the file contents and path. Digests may identify known files. Opening a file can warm caches and affect access times. Measure a regular local UTF-8 file up to 4 MiB; the operation covers opening, reading, decoding and splitting lines. No code is imported. Cache state, power mode and other environmental conditions must be matched by the operator. This operation does not measure desktop presentation. Host PSI is system-wide and separate. A host sample alone returns unknown. An empty sample means unavailable, never zero pressure.

## Evidence and interpretation

* The synthetic document operation took 500 ms against 100 ms. Lock wait increased by 400 ms. Halving the current 440 ms wait in the fixed schedule predicts 280 ms, still above the 200 ms target. The editor revision changed; the cause of contention is unknown. The lock row opens the corresponding OzmaSpan visit. Studio v2 admitted all three visits; the export carries the traversal, not the performance report. Export only a fully disclosable graph.
* The local README probe produced 0.074 ms on the fifth run against a 0.071 ms lower median, within the example's 20% tolerance. These short measurements demonstrate the pipeline; they are sensitive to timer noise. A separate one-second Linux PSI sample showed I/O `some` 39.75% and `full` 32.42%. There is no evidence linking that pressure to the document probe.
* `--trial` creates its own lock and worker thread. One seven-sample median run measured 3.088 ms before, 0.001 ms during suspension and 3.078 ms after restoration. No user process, service, policy or device is changed. These trial results cannot establish causation for the supplied capture.

## Capture and decision contract

`native_why.demo()` provides a complete `ozagia.performance.inquiry/1` example. Each window is a finalized claim by the supplying owner with an actor, workload, environment, wall start (`at_ns`), version pins, scoped observations and one single-clock interval per visit. Up to 64 historical windows are accepted. Input files are capped at 8 MiB. Unknown fields, reused occurrences or observation keys, wrong revisions and inconsistent intervals are refused. The host authenticates provenance and clock comparability. Sequential paths must reach a journey terminal. Concurrent observations are scored as causal work only; no concurrent journey acceptance is implied.

`core.performance_inquiry.inquire` compares at least three matching completed earlier occurrences. The representative run is the lower median by elapsed time, breaking ties by latest start and occurrence ID. This keeps explanation categories attached to an actual trace. The tolerance is a policy parameter, not a statistical significance claim. Target and regression outcomes are independent. Tied paths and unexplained gaps suppress attribution and predictions. A smaller observed category can become limiting after a hypothetical change. The estimate preserves causal dependencies and measured idle gaps; it assumes no new contention, schedule changes or extra work.

The host-only `native_why.with_delta(request, changes, actor)` resolves historical component points via the existing scoped OzmaDelta reader. A temporary ledger test created a policy, revised an editor setting through independent review, verified versions 1 and 2 and rejected an unauthorized reader. Input-supplied change references remain declared. Revision differences, PSI and wait categories do not identify a competing workload without additional evidence.
