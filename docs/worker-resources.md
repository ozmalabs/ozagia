# Opt-in worker resource history

`ozagia.provider_metrics.WorkerResourceHistory` stores bounded, thread-safe
measurements in memory. Instantiate it explicitly; it does not enable
collection by itself. Supply only a caller-projected visible worker node ID,
never a raw actor identity, prompt, or provider response. `run_review_matrix`
already accepts an optional `metrics_sink`; it invokes that sink with each
successful call's measurement. The Studio feed can separately receive a
trusted `worker_resources(visible_worker_id)` lookup callback and publishes a
validated result under the worker node's `resources` key.

Each exported object has exactly `thread_cpu_ns`, `process_peak_rss_bytes`,
`gpu_memory_bytes`, `input_tokens`, and `output_tokens`. Values are safe
integers or `null`; unavailable GPU data stays null. This data is local
telemetry, not a claim about remote provider resource use. History and worker
count are capped by constructor options.

For a host that has already bound a review runner to one visible worker:

```python
from functools import partial
from ozagia.provider_metrics import WorkerResourceHistory
from ozagia.harness.review import run_review_matrix
from ozagia.studio_feed import publish

history = WorkerResourceHistory()
run_review_matrix(plan, packet, model_runner=runner,
                  metrics_sink=partial(history, visible_worker_id))
publish(owner, project_id, once=True, worker_resources=history.latest)
```

Use a separate history for each authorized project binding. Dispose of it on
revocation or reassignment. For live use, keep the publisher in the same process
with `once=False` on a separate thread. The default command-line publisher has
no runner binding. GPU memory sampling also needs `measure_gpu=True` on the
review call. RSS is the local process lifetime peak, GPU memory is shared by
the process, and CPU is the calling thread's elapsed CPU time. Studio charts
the latest values observed at each graph revision. Repeated values can refer
to the same call. Do not sum them as distinct usage records.
