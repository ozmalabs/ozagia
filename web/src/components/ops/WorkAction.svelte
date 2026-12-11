<script lang="ts" module>
  export type WorkMode = 'start' | 'assign' | 'start-queued' | 'cancel' | 'stop' | 'finish';
</script>

<script lang="ts">
  import { postJson } from '../../lib/api';
  import { lines, refsProblem, REF_RE, requestKey } from '../../lib/ops';
  import type { GoalPayload, GoalWork } from '../../lib/types';
  import OperationDialog from '../OperationDialog.svelte';

  let {
    open = $bindable(false),
    mode,
    goal,
    work,
    ondone,
  }: { open?: boolean; mode: WorkMode; goal: GoalPayload; work: GoalWork; ondone: () => void } = $props();

  const OUTCOMES = ['succeeded', 'failed', 'cancelled', 'uncertain'] as const;
  let reason = $state('');
  let worker = $state('');
  let assignment = $state('');
  let outcome = $state<(typeof OUTCOMES)[number]>('succeeded');
  let detail = $state('');
  let refsText = $state('');
  let key = $state('');

  const queued = $derived(work.attempts.find((a) => a.state === 'queued'));
  const running = $derived(work.attempts.find((a) => a.state === 'running'));

  $effect(() => {
    if (open) {
      reason = worker = assignment = detail = refsText = '';
      outcome = 'succeeded';
      key = requestKey(mode);
    }
  });

  const refs = $derived(lines(refsText));
  const base = $derived({ project_id: goal.project_id, intent_id: goal.intent_id });

  const spec = $derived.by(() => {
    const at = [
      { label: 'Journal', value: `${goal.project_name} outcomes journal` },
      { label: 'Work', value: work.title },
      { label: 'Revision', value: String(work.revision) },
    ];
    switch (mode) {
      case 'start':
        return {
          title: 'Start work',
          intro: 'Records that you started this work by hand. No worker or model is launched.',
          confirm: 'Record start',
          effects: at,
          problem: null,
          problemField: null,
          submit: () => postJson('/api/work/start', { ...base, work_id: work.work_id, revision_hash: work.revision_hash, idempotency_key: key }),
        };
      case 'start-queued':
        return {
          title: 'Start the assigned attempt',
          intro: `Records the start of the attempt assigned to ${queued?.worker_ref ?? 'a worker'}. It does not launch the worker.`,
          confirm: 'Record start',
          effects: [...at, { label: 'Attempt', value: queued?.attempt_id ?? '' }, { label: 'Worker', value: queued?.worker_ref ?? '' }],
          problem: queued ? null : 'This work has no queued assignment.',
          problemField: null,
          submit: () =>
            postJson('/api/work/start', {
              ...base,
              work_id: work.work_id,
              attempt_id: queued?.attempt_id,
              revision_hash: work.revision_hash,
              idempotency_key: key,
            }),
        };
      case 'assign':
        return {
          title: 'Assign to a worker',
          intro: 'Records a queued attempt for an existing worker. It does not launch the worker or a model.',
          confirm: 'Record assignment',
          effects: [...at, { label: 'Worker', value: worker.trim() }, { label: 'Assignment', value: assignment.trim() }],
          problem: !REF_RE.test(worker.trim())
            ? 'Give the worker reference (an existing Ozagia worker ID).'
            : !REF_RE.test(assignment.trim())
              ? 'Give a stable assignment reference for this dispatch.'
              : null,
          problemField: !REF_RE.test(worker.trim()) ? 'work-worker' : !REF_RE.test(assignment.trim()) ? 'work-assignment' : null,
          submit: () =>
            postJson('/api/work/queue-attempt', {
              ...base,
              work_id: work.work_id,
              revision_hash: work.revision_hash,
              worker_ref: worker.trim(),
              assignment_ref: assignment.trim(),
              idempotency_key: key,
            }),
        };
      case 'cancel':
        return {
          title: 'Cancel queued work',
          intro: 'Cancels work that has not started. The journal keeps the work and the reason.',
          confirm: 'Record cancellation',
          effects: [...at, { label: 'Reason', value: reason.trim() }],
          problem: reason.trim() ? null : 'Say why the work is cancelled.',
          problemField: reason.trim() ? null : 'work-reason',
          submit: () =>
            postJson('/api/work/cancel', { ...base, work_id: work.work_id, revision_hash: work.revision_hash, reason: reason.trim(), idempotency_key: key }),
        };
      case 'stop':
        return {
          title: queued && work.state === 'queued' ? 'Stop the queued assignment' : 'Stop work',
          intro:
            'Records an operator stop and ends any queued or running attempt. A cooperative local worker is signalled; an external process is not forcibly stopped.',
          confirm: 'Record stop',
          effects: [...at, { label: 'Reason', value: reason.trim() }],
          problem: reason.trim() ? null : 'Say why the work is stopped.',
          problemField: reason.trim() ? null : 'work-reason',
          submit: () =>
            postJson('/api/work/interrupt', { ...base, work_id: work.work_id, revision_hash: work.revision_hash, reason: reason.trim(), idempotency_key: key }),
        };
      case 'finish':
      default:
        return {
          title: 'Finish the attempt',
          intro: 'Records how the running attempt ended. Success needs evidence recorded for the current revision.',
          confirm: `Record ${outcome}`,
          effects: [
            ...at,
            { label: 'Attempt', value: running?.attempt_id ?? '' },
            { label: 'Outcome', value: outcome },
            { label: 'Note', value: detail.trim() },
            { label: 'Evidence', value: refs.join('\n') || 'none' },
          ],
          problem: !running
            ? 'This work has no running attempt.'
            : !detail.trim()
              ? 'Add a short note on how it ended.'
              : detail.length > 4000
                ? 'Keep the note under 4,000 characters.'
                : refsProblem(refs, { min: outcome === 'succeeded' ? 1 : 0, max: 64, label: 'evidence references' }),
          problemField: !running ? null : !detail.trim() || detail.length > 4000 ? 'work-detail' : refsProblem(refs, { min: outcome === 'succeeded' ? 1 : 0, max: 64, label: 'evidence references' }) ? 'work-refs' : null,
          submit: () =>
            postJson('/api/work/finish', {
              ...base,
              attempt_id: running?.attempt_id,
              outcome,
              detail: detail.trim(),
              evidence_refs: refs,
              idempotency_key: key,
            }),
        };
    }
  });
</script>

<OperationDialog
  bind:open
  title={spec.title}
  intro={spec.intro}
  problem={spec.problem}
  problemField={spec.problemField}
  confirmLabel={spec.confirm}
  effects={spec.effects}
  submit={spec.submit}
  {ondone}
>
  {#snippet fields()}
    {#if mode === 'assign'}
      <label for="work-worker">Worker reference</label>
      <input id="work-worker" bind:value={worker} maxlength="128" />
      <label for="work-assignment">Assignment reference</label>
      <input id="work-assignment" bind:value={assignment} maxlength="128" />
    {:else if mode === 'cancel' || mode === 'stop'}
      <label for="work-reason">Reason</label>
      <input id="work-reason" bind:value={reason} maxlength="300" />
    {:else if mode === 'finish'}
      <label for="work-outcome">Outcome</label>
      <select id="work-outcome" bind:value={outcome}>
        {#each OUTCOMES as value (value)}<option {value}>{value}</option>{/each}
      </select>
      <label for="work-detail">Note</label>
      <textarea id="work-detail" rows="3" bind:value={detail} maxlength="4000"></textarea>
      <label for="work-refs"
        >Evidence references <span class="hint">one per line{outcome === 'succeeded' ? ', required for success' : ''}</span></label
      >
      <textarea id="work-refs" rows="3" bind:value={refsText}></textarea>
    {:else}
      <p class="hint">Review the work and revision on the next step.</p>
    {/if}
  {/snippet}
</OperationDialog>
