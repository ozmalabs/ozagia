<script lang="ts">
  import { untrack } from 'svelte';
  import { getJson } from '../lib/api';
  import { actorLabel } from '../lib/assurance';
  import { absoluteTime, relativeTime } from '../lib/format';
  import { lastCursor, saveCursor } from '../lib/goal.svelte';
  import { href } from '../lib/routes';
  import { trackerUrl } from '../lib/tracker';
  import type { GoalPayload, ReturnToWork } from '../lib/types';
  import Chip from './Chip.svelte';
  import InstructionMap from './InstructionMap.svelte';

  let { goal, ondecide }: { goal: GoalPayload; ondecide: () => void } = $props();

  /** Who recorded a gate's decision: a person, or the gate policy for automatic approvals. */
  function decidedBy(gate: GoalPayload['gates'][number]): string | undefined {
    const ref = gate.decision?.record_id;
    return ref ? goal.decisions.find((d) => d.record_id === ref)?.actor : undefined;
  }

  let since = $state<ReturnToWork | null>(null);
  let sinceFrom = $state<number | null>(null);

  // "Since you were last here" reads from this browser's last checkpoint for
  // the goal, then moves the checkpoint to the current journal cursor.
  $effect(() => {
    const projectId = goal.project_id;
    const intentId = goal.intent_id;
    const cursor = goal.cursor;
    untrack(async () => {
      const previous = lastCursor(projectId, intentId);
      if (previous !== null && previous < cursor) {
        try {
          since = await getJson<ReturnToWork>('/api/project/return-to-work', {
            project_id: projectId,
            intent_id: intentId,
            after: previous,
            limit: 50,
          });
          sinceFrom = previous;
        } catch {
          since = null;
        }
      }
      saveCursor(projectId, intentId, cursor);
    });
  });

  const changes = $derived(
    since ? [...since.blocked_steps, ...since.decisions, ...since.approval_requests, ...since.milestones].sort((a, b) => a.seq - b.seq) : [],
  );
  const pending = $derived(goal.pending_decision);
</script>

{#if pending}
  <section class="next act" aria-labelledby="next-title">
    <h2 id="next-title">Decision needed</h2>
    <p>Gate <code>{pending.gate_id}</code>{#if pending.target}{' '}on {pending.target}{/if} is waiting for a decision.</p>
    {#if goal.writes && (goal.role === 'approver' || goal.role === 'owner')}
      <p><button type="button" class="button" data-variant="act" onclick={ondecide}>Decide</button></p>
    {:else if goal.writes}
      <p class="muted">Deciding needs the approver role on this project.</p>
    {/if}
  </section>
{:else if goal.blocker}
  <section class="next" aria-labelledby="next-title">
    <h2 id="next-title">Next step</h2>
    <p>{goal.blocker.summary}</p>
  </section>
{/if}

{#if since && changes.length}
  <section aria-labelledby="since-title">
    <h2 id="since-title">Since you were last here</h2>
    <ul class="changes">
      {#each changes.slice(-12) as change (change.record_id)}
        <li>
          <span>{change.summary}</span>
          <time datetime={new Date(change.timestamp).toISOString()}>{relativeTime(change.timestamp)}</time>
        </li>
      {/each}
    </ul>
    {#if changes.length > 12 || since.more}
      <p class="muted">More changes since journal position {sinceFrom}; the History tab lists them all.</p>
    {/if}
  </section>
{/if}

<InstructionMap {goal} />
<p class="goal-run"><a href={href.goalRun(goal.project_id, goal.intent_id)}>Start a run for this goal</a></p>

<section aria-labelledby="criteria-title">
  <h2 id="criteria-title">Success criteria</h2>
  {#if goal.criteria.length}
    <ul class="criteria">
      {#each goal.criteria as row (row.criterion)}
        <li>
          <Chip label={row.status === 'satisfied' ? 'Met' : 'Open'} tone={row.status === 'satisfied' ? 'ok' : 'neutral'} />
          <span>{row.criterion}</span>
        </li>
      {/each}
    </ul>
  {:else}
    <p class="muted">No success criteria. Revise the goal to add them.</p>
  {/if}
</section>

<section aria-labelledby="evidence-title">
  <h2 id="evidence-title">Evidence</h2>
  {#if goal.evidence.verified.length || goal.evidence.pending.length}
    <ul class="criteria">
      {#each goal.evidence.verified as item, i (item.record_id ?? i)}
        <li><Chip label="Verified" tone="ok" /><span>{item.source ?? ''} {(item.refs ?? []).join(', ')}</span></li>
      {/each}
      {#each goal.evidence.pending as item, i (item.record_id ?? i)}
        <li><Chip label="Claimed" /><span>{item.source ?? ''} {(item.refs ?? []).join(', ')}</span></li>
      {/each}
    </ul>
  {:else}
    <p class="muted">No evidence recorded for this goal.</p>
  {/if}
</section>

{#if goal.gates.length || goal.decisions.length}
  <section aria-labelledby="gates-title">
    <h2 id="gates-title">Gates and decisions</h2>
    <ul class="criteria">
      {#each goal.gates as gate (gate.gate_id + (gate.record_id ?? ''))}
        <li>
          <Chip label={gate.decision?.status ?? gate.status} tone={gate.status === 'pending' ? 'act' : 'neutral'} />
          <span><code>{gate.gate_id}</code>{#if gate.target}{' '}· {gate.target}{/if}{#if gate.revision_current === false}{' '}· earlier revision{/if}{#if decidedBy(gate)}{' '}· decided by <span title={decidedBy(gate)}>{actorLabel(decidedBy(gate) ?? '')}</span>{/if}</span>
        </li>
      {/each}
    </ul>
  </section>
{/if}

{#if goal.tracker_references.length}
  <section aria-labelledby="tracker-title">
    <h2 id="tracker-title">Tracker references</h2>
    <ul class="criteria">
      {#each goal.tracker_references as ref (ref.tracker + ref.item)}
        {@const url = trackerUrl(ref.url, ref.tracker)}
        <li>
          <Chip label={ref.status === 'unknown' ? 'Not verified' : ref.status} />
          <span>
            {#if url}
              <a href={url.href} target="_blank" rel="noopener noreferrer">{ref.title ?? ref.item} on {url.host}{url.pathname}<span class="visually-hidden"> (opens in a new tab)</span></a>
            {:else}
              {ref.title ?? ref.item} ({ref.tracker})
            {/if}
            {#if ref.post_history.length}
              · {ref.post_history_count} recorded post{ref.post_history_count === 1 ? '' : 's'}, last {absoluteTime(ref.post_history[ref.post_history.length - 1].timestamp)}
            {/if}
          </span>
          {#if ref.post_history.length}
            <details>
              <summary>Recorded tracker evidence</summary>
              <ul>
                {#each [...ref.post_history].reverse() as entry (entry.record_id)}
                  {@const comment = entry.comment_id ? trackerUrl(entry.permalink, ref.tracker, { comment: true }) : null}
                  <li>
                    {entry.source === 'manual-tracker-post' ? 'Operator-reported post; remote content not verified' : `Comment check: ${entry.result ?? 'result not recorded'}`}
                    · {absoluteTime(entry.timestamp)}{#if entry.draft} · Draft {entry.draft}{/if}
                    {#if comment} · <a href={comment.href} target="_blank" rel="noopener noreferrer">Open comment {entry.comment_id}<span class="visually-hidden"> (opens in a new tab)</span></a>{/if}
                  </li>
                {/each}
              </ul>
              {#if ref.post_history_count > ref.post_history.length}
                <p>Showing the latest {ref.post_history.length} of {ref.post_history_count} tracker records.</p>
              {/if}
            </details>
          {/if}
        </li>
      {/each}
    </ul>
  </section>
{/if}

<style>
  section {
    margin-top: var(--space-5);
    display: grid;
    gap: var(--space-2);
  }

  .next {
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .next.act {
    background: var(--color-act-surface);
    border-color: var(--color-act);
  }

  ul {
    margin: 0;
    padding: 0;
    list-style: none;
    display: grid;
    gap: var(--space-2);
  }

  .changes li {
    display: flex;
    justify-content: space-between;
    gap: var(--space-3);
    font-size: var(--text-sm);
  }

  .changes time {
    color: var(--color-text-ambient);
    white-space: nowrap;
  }

  .criteria li {
    display: flex;
    gap: var(--space-3);
    align-items: baseline;
    overflow-wrap: anywhere;
  }

  .muted {
    color: var(--color-text-muted);
  }
</style>
