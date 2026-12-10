<script lang="ts">
  import type { AttentionLevel } from '../lib/attention';
  import { relativeTime, stateLabel, workSummary } from '../lib/format';
  import { href } from '../lib/routes';
  import type { IntentRow } from '../lib/types';
  import Chip from './Chip.svelte';
  import Row from './Row.svelte';

  let { goal, projectId }: { goal: IntentRow; projectId: string } = $props();

  const CLOSED = new Set(['completed', 'cancelled', 'closed', 'failed']);
  const level = $derived<AttentionLevel>(
    goal.pending_decision ? 'act' : CLOSED.has(goal.state) ? 'ambient' : 'aware',
  );
  const state = $derived(stateLabel(goal.state));
  const work = $derived(workSummary(goal.work_summary?.by_state));
</script>

<Row title={goal.requested_outcome} href={href.goal(projectId, goal.intent_id)} {level}>
  {#snippet meta()}
    {#if work}{work}{' · '}{/if}updated <time datetime={new Date(goal.updated_at).toISOString()}>{relativeTime(goal.updated_at)}</time>
  {/snippet}
  {#snippet status()}
    {#if goal.pending_decision}<Chip label="Decision needed" tone="act" />{/if}
    {#if goal.blocker}<Chip label="Blocked" tone="danger" />{/if}
    <Chip label={state.label} tone={state.tone} />
  {/snippet}
</Row>
