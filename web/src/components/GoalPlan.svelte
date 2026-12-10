<script lang="ts">
  import { relativeTime, stateLabel } from '../lib/format';
  import type { GoalPayload, GoalWork } from '../lib/types';
  import Chip from './Chip.svelte';
  import Row from './Row.svelte';
  import type { WorkMode } from './ops/WorkAction.svelte';

  let {
    goal,
    act,
    onadd,
  }: { goal: GoalPayload; act: (work: GoalWork, mode: WorkMode) => void; onadd: () => void } = $props();

  const OPEN = new Set(['queued', 'running', 'waiting']);
  const current = $derived(goal.work.filter((w) => w.revision_current));
  const older = $derived(goal.work.filter((w) => !w.revision_current));
  const names = $derived(Object.fromEntries(goal.work.map((w) => [w.work_id, w.title])));
  const canWrite = $derived(goal.writes && goal.linked && ['accepted', 'running', 'waiting_decision'].includes(goal.status));

  /** The one primary action for a work item, then the rest for its menu. */
  function actions(work: GoalWork): { primary: { mode: WorkMode; label: string } | null; more: { mode: WorkMode; label: string }[] } {
    if (!canWrite || !work.revision_current) return { primary: null, more: [] };
    const queued = work.attempts.find((a) => a.state === 'queued');
    const running = work.attempts.find((a) => a.state === 'running');
    if (running) return { primary: { mode: 'finish', label: 'Finish' }, more: [{ mode: 'stop', label: 'Stop work' }] };
    if (work.state === 'waiting') return { primary: { mode: 'stop', label: 'Stop work' }, more: [] };
    if (work.state !== 'queued') return { primary: null, more: [] };
    if (queued) {
      return {
        primary: work.blocked_by.length ? null : { mode: 'start-queued', label: 'Start' },
        more: [{ mode: 'stop', label: 'Stop the assignment' }],
      };
    }
    return {
      primary: work.blocked_by.length ? null : { mode: 'start', label: 'Start' },
      more: [
        ...(work.blocked_by.length ? [] : [{ mode: 'assign' as WorkMode, label: 'Assign to a worker' }]),
        { mode: 'cancel', label: 'Cancel' },
      ],
    };
  }

  function latest(work: GoalWork) {
    return work.attempts[work.attempts.length - 1];
  }
</script>

<section aria-labelledby="plan-current">
  <div class="head">
    <h2 id="plan-current">Current work <span class="count num">{current.length}</span></h2>
    {#if canWrite}<button type="button" class="button" onclick={onadd}>Add work</button>{/if}
  </div>
  {#if goal.work_truncated}
    <p class="muted">Showing the newest {goal.work.length} of {goal.work_total} work items.</p>
  {/if}
  {#if current.length}
    <ul class="list" aria-label="Current work">
      {#each current as work (work.work_id)}
        {@const state = stateLabel(work.state)}
        {@const a = actions(work)}
        {@const last = latest(work)}
        <Row title={work.title} level={OPEN.has(work.state) ? 'aware' : 'ambient'}>
          {#snippet meta()}
            {work.kind}
            {#if work.blocked_by.length}· waits for {work.blocked_by.map((id) => names[id] ?? id).join(', ')}{/if}
            {#if last}· {last.state === 'terminal' ? `last attempt ${last.outcome}` : `attempt ${last.state}`}{#if last.worker_ref}{' '}by {last.worker_ref}{/if}{#if last.finished_at ?? last.started_at}{' '}{relativeTime((last.finished_at ?? last.started_at) as number)}{/if}{/if}
            {#if work.description}<br /><span class="desc">{work.description}</span>{/if}
          {/snippet}
          {#snippet status()}
            {#if work.blocked_by.length && work.state === 'queued'}<Chip label="Waiting" />{/if}
            <Chip label={state.label} tone={state.tone} />
          {/snippet}
          {#snippet action()}
            {#if a.primary}
              {@const primary = a.primary}
              <button type="button" class="button" onclick={() => act(work, primary.mode)}>
                {primary.label}<span class="visually-hidden">: {work.title}</span>
              </button>
            {/if}
            {#if a.more.length}
              <details class="more">
                <summary class="button" data-variant="quiet">More<span class="visually-hidden">: {work.title}</span></summary>
                <div class="menu">
                  {#each a.more as item (item.mode)}
                    <button type="button" class="button" data-variant="quiet" onclick={(e) => {
                      (e.currentTarget.closest('details') as HTMLDetailsElement).open = false;
                      act(work, item.mode);
                    }}>{item.label}</button>
                  {/each}
                </div>
              </details>
            {/if}
          {/snippet}
        </Row>
      {/each}
    </ul>
  {:else}
    <p class="muted">
      No work is planned for the current revision.{#if canWrite}{' '}Add work to start planning.{/if}
    </p>
  {/if}
</section>

{#if older.length}
  <details class="older">
    <summary>Earlier revisions <span class="num">({older.length})</span></summary>
    <ul class="list">
      {#each older as work (work.work_id)}
        {@const state = stateLabel(work.state)}
        <Row title={work.title} level="ambient">
          {#snippet meta()}revision {work.revision}{#if work.stale_reason}{' '}· {work.stale_reason}{/if}{/snippet}
          {#snippet status()}<Chip label={state.label} tone="neutral" />{/snippet}
        </Row>
      {/each}
    </ul>
  </details>
{/if}

<style>
  section,
  .older {
    margin-top: var(--space-5);
    display: grid;
    gap: var(--space-3);
  }

  .head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-3);
  }

  .count {
    color: var(--color-text-muted);
    font-weight: 400;
    margin-left: var(--space-1);
  }

  .list {
    margin: 0;
    padding: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .desc {
    color: var(--color-text-muted);
  }

  summary {
    cursor: pointer;
    color: var(--color-text-muted);
  }

  .more {
    position: relative;
    display: inline-block;
    margin-left: var(--space-2);
  }

  .more summary {
    list-style: none;
    color: inherit;
  }

  .more summary::-webkit-details-marker {
    display: none;
  }

  .menu {
    position: absolute;
    right: 0;
    top: calc(100% + var(--space-1));
    z-index: 4;
    display: grid;
    min-width: 12rem;
    padding: var(--space-1);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    box-shadow: var(--shadow-raised);
  }

  .menu .button {
    justify-content: flex-start;
  }
</style>
