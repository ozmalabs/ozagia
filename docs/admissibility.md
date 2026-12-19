# Admissibility in supervised development

`ozagia.core.admissibility.development_projection` describes how to reach a
verified change. It builds data for the SDK `ozma-interaction` Rust resolver.
The host supplies an authorized context, trusted clock, scoped facts and
durable attempt history. The helper does not inspect repositories, import a
target, run the SDK or infer grants from the queue. `agent_view` accepts only
the correlated report from the trusted host. Its output is a read-only view;
there is no agent execution path. This is an opt-in draft integration.

```python
from ozagia.core.admissibility import development_projection, agent_view

context = dict(actor='reviewer', scope='repo', subject='task.1',
               incarnation='commit.a', intent_revision='1',
               occurrence='review.1', snapshot='snapshot.7')
read = dict(id='read.allowed', source='fixture', context=context,
            observed_ms=1, expires_ms=20, evidence='verified')
projection = development_projection(context, 10, [read], [])
# A trusted host resolves this exact projection with the SDK. Given its JSON:
# view = agent_view(projection, resolution_json, now_ms=10)
# assert view['tasks'] == ['inspect.task']
```

The review flow can offer inspection, a local preview, a check and an independent
decision. A proposed application also requires a current task claim, host lease,
write permission, checks and review. A receipt is followed by observation. No
step, including `propose.apply`, grants authority. A change in the target commit
requires a new context; an attempted contribution remains blocked until reconciled.
An empty task list may mean residuals remain. Only `satisfied` describes observed
completion. Do not feed arbitrary CLI output, model text or raw Tenet call history
to this adapter. The caller owns source validation and pre-disclosure filtering.
