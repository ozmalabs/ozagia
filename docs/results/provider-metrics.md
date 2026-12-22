# Local review runner telemetry

Pass `metrics_sink=rows.append` to `ozagia.harness.review.run_review_matrix`
to receive one measurement per successfully normalized runner response. The
sink runs in the calling worker thread; it must be thread-safe. Sink errors
cannot reissue a completed model request. There is no default persistence.

`elapsed_ns` and `thread_cpu_ns` cover the local call and normalization.
`process_peak_rss_bytes` describes the Linux runner process lifetime. With
`measure_gpu=True`, an optional bounded `/usr/bin/nvidia-smi` query sums
memory for the current process at completion. These process-wide fields can
overlap across concurrent calls; do not sum them across worker rows. Remote
servers and subprocesses are outside the measurement boundary. Token counts
are copied only from reported usage. Unavailable values are `None`.

No prompt, response, model identity, PID or path is included in a measurement.
The API is independent of graph workload counts. The tests use an injected
runner and a disposable GPU query fixture; they never call a model provider.
