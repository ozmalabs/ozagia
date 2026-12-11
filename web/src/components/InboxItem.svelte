<script lang="ts">
  import { describeError } from '../lib/api';
  import { AWARE_RANK } from '../lib/attention';
  import { absoluteTime, relativeTime } from '../lib/format';
  import { inbox, replay, snooze } from '../lib/inbox.svelte';
  import { href } from '../lib/routes';
  import type { AttentionItem } from '../lib/types';
  import Chip from './Chip.svelte';
  import Row from './Row.svelte';

  let { item, snoozed = false }: { item: AttentionItem; snoozed?: boolean } = $props();

  let error = $state<string | null>(null);
  let menu: HTMLDetailsElement | undefined = $state();

  const KIND: Record<string, string> = {
    decision: 'Decision needed',
    blocker: 'Needs an operation',
    failed: 'Failed',
    stale: 'Out of date',
    contradiction: 'Research contradiction',
    aware: 'Approved automatically',
    run_request: 'Run waiting for approval',
    run: 'Run stopped',
    run_update: 'Run update',
    run_request_outcome: 'Run request decided',
  };
  const tone = $derived(
    item.kind === 'decision' || item.kind === 'run_request' ? 'act' : item.kind === 'failed' ? 'danger' : 'neutral',
  );
  const first = $derived(item.members[0]);
  const presented = $derived(item.members.some((m) => m.presented.length));
  const until = $derived(Math.min(...item.members.map((m) => m.snoozed_until ?? Infinity)));

  /** Research contradictions open on the goal's Investigate lens, where the linked records are. */
  function itemHref(entry: AttentionItem): string {
    if (entry.kind === 'run' || entry.kind === 'run_update') return href.run(entry.intent_id);
    if (entry.kind === 'run_request' || entry.kind === 'run_request_outcome') return href.runs();
    if (entry.kind === 'contradiction') return href.goalInvestigate(entry.project_id, entry.intent_id);
    return href.goal(entry.project_id, entry.intent_id);
  }

  function tomorrowMorning(): number {
    const date = new Date();
    date.setDate(date.getDate() + 1);
    date.setHours(9, 0, 0, 0);
    return date.getTime();
  }

  async function run(action: () => Promise<void>) {
    error = null;
    try {
      await action();
      if (menu) menu.open = false;
    } catch (failure) {
      error = describeError(failure);
    }
  }
</script>

<Row title={item.title} level={snoozed || item.rank === AWARE_RANK ? 'ambient' : item.urgent ? 'act' : 'aware'}>
  {#snippet meta()}
    {#if item.members.length === 1}{first.label}{:else}{item.members.length} items: {item.members
        .map((m) => m.label)
        .join('; ')}{/if}
    · {item.project_name} ·
    {#if snoozed}
      snoozed until <time datetime={new Date(until).toISOString()}>{absoluteTime(until)}</time>
    {:else}
      since <time datetime={new Date(item.since).toISOString()} title={absoluteTime(item.since)}
        >{relativeTime(item.since)}</time
      >
    {/if}
    {#if error}<span class="error" role="status"> · {error}</span>{/if}
  {/snippet}
  {#snippet status()}
    <Chip label={KIND[item.kind] ?? item.kind} tone={snoozed ? 'neutral' : tone} />
  {/snippet}
  {#snippet action()}
    {#if snoozed}
      {#if inbox.value.status === 'ready' && inbox.value.data.personal}
        <button type="button" class="button" onclick={() => run(() => snooze(item, null))}>
          Show now<span class="visually-hidden">: {item.title}</span>
        </button>
      {/if}
    {:else}
      <a
        class="button"
        data-variant={item.urgent ? 'act' : undefined}
        href={itemHref(item)}
      >
        {item.kind === 'run_request' ? 'Decide' : item.kind.startsWith('run') ? 'Open' : 'Review'}<span
          class="visually-hidden">: {item.title}</span
        >
      </a>
      {#if inbox.value.status === 'ready' && inbox.value.data.personal}
        <details class="more" bind:this={menu}>
          <summary class="button" data-variant="quiet">Later<span class="visually-hidden">: {item.title}</span></summary>
          <div class="menu">
            <button type="button" class="button" data-variant="quiet" onclick={() => run(() => snooze(item, Date.now() + 3_600_000))}
              >Snooze 1 hour</button
            >
            <button type="button" class="button" data-variant="quiet" onclick={() => run(() => snooze(item, tomorrowMorning()))}
              >Snooze until tomorrow 9:00</button
            >
            {#if presented}
              <button type="button" class="button" data-variant="quiet" onclick={() => run(() => replay(item))}
                >Notify again</button
              >
            {/if}
          </div>
        </details>
      {/if}
    {/if}
  {/snippet}
</Row>

<style>
  .more {
    position: relative;
    display: inline-block;
    margin-left: var(--space-2);
  }

  summary {
    list-style: none;
  }

  summary::-webkit-details-marker {
    display: none;
  }

  .menu {
    position: absolute;
    right: 0;
    top: calc(100% + var(--space-1));
    z-index: 4;
    display: grid;
    min-width: 14rem;
    padding: var(--space-1);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    box-shadow: var(--shadow-raised);
  }

  .menu .button {
    justify-content: flex-start;
  }

  .error {
    color: var(--color-danger);
  }
</style>
