<script lang="ts">
  import { postJson } from '../../lib/api';
  import { lines, requestKey } from '../../lib/ops';
  import type { GoalPayload } from '../../lib/types';
  import OperationDialog from '../OperationDialog.svelte';

  let { open = $bindable(false), goal, ondone, onstale }: {
    open?: boolean; goal: GoalPayload; ondone: () => void; onstale: () => void;
  } = $props();

  let outcome = $state('');
  let criteriaText = $state('');
  let reason = $state('');
  let key = $state('');

  $effect(() => {
    if (open) {
      outcome = goal.revision.requested_outcome;
      criteriaText = goal.revision.criteria.join('\n');
      reason = '';
      key = requestKey('revise');
    }
  });

  const criteria = $derived(lines(criteriaText));
  const staling = $derived(
    goal.work.filter((w) => w.revision_current && (w.state === 'queued' || w.state === 'running' || w.state === 'waiting')),
  );
  /** The first problem with the form, and the field it is about. */
  const check = $derived<{ message: string; field: string } | null>(
    !outcome.trim()
      ? { message: 'Describe the outcome.', field: 'revise-outcome' }
      : outcome.length > 4000
        ? { message: 'Keep the outcome under 4,000 characters.', field: 'revise-outcome' }
        : outcome.trim() === goal.revision.requested_outcome &&
            criteria.join('\n') === goal.revision.criteria.join('\n')
          ? { message: 'Change the outcome or the criteria to revise the goal.', field: 'revise-outcome' }
          : criteria.length > 32 || criteria.some((c) => c.length > 300)
            ? { message: 'Use at most 32 criteria of 300 characters each.', field: 'revise-criteria' }
            : new Set(criteria).size !== criteria.length
              ? { message: 'Each success criterion must be different.', field: 'revise-criteria' }
              : !reason.trim()
                ? { message: 'Say why the goal is changing.', field: 'revise-reason' }
                : reason.length > 300
                  ? { message: 'Keep the reason under 300 characters.', field: 'revise-reason' }
                  : null,
  );
  const problem = $derived(check?.message ?? null);
  const problemField = $derived(check?.field ?? null);
</script>

<OperationDialog
  bind:open
  title="Revise goal"
  intro="A revision replaces the goal's current wording. The journal keeps every earlier revision."
  {problem}
  {problemField}
  conflictRecovery={{ code: 'stale_intent_revision', label: 'Close and refresh goal', refresh: onstale }}
  confirmLabel="Record revision {goal.revision.revision + 1}"
  effects={[
    { label: 'Journal', value: `${goal.project_name} outcomes journal` },
    { label: 'Revision', value: `${goal.revision.revision} → ${goal.revision.revision + 1}` },
    { label: 'Outcome', value: outcome.trim() },
    { label: 'Criteria', value: criteria.join('\n') || 'none' },
    { label: 'Reason', value: reason.trim() },
    {
      label: 'Becomes stale',
      value: staling.length ? staling.map((w) => w.title).join('\n') : 'no open work',
    },
  ]}
  submit={() =>
    postJson('/api/intent/revise', {
      project_id: goal.project_id,
      intent_id: goal.intent_id,
      expected_revision: goal.revision.revision,
      requested_outcome: outcome.trim(),
      criteria,
      reason: reason.trim(),
      idempotency_key: key,
    })}
  {ondone}
>
  {#snippet fields()}
    <label for="revise-outcome">Outcome</label>
    <textarea id="revise-outcome" rows="3" bind:value={outcome} maxlength="4000"></textarea>
    <label for="revise-criteria">Success criteria <span class="hint">one per line</span></label>
    <textarea id="revise-criteria" rows="4" bind:value={criteriaText}></textarea>
    <label for="revise-reason">Why is it changing?</label>
    <input id="revise-reason" bind:value={reason} maxlength="300" />
  {/snippet}
</OperationDialog>
