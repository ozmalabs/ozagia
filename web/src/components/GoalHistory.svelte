<script lang="ts">
  import { untrack } from 'svelte';
  import { describeError, getJson } from '../lib/api';
  import { actorLabel } from '../lib/assurance';
  import { absoluteTime } from '../lib/format';
  import type { JournalEvent } from '../lib/types';
  import Inspector from './Inspector.svelte';

  let { projectId, intentId }: { projectId: string; intentId: string } = $props();

  let events = $state<JournalEvent[]>([]);
  let total = $state(0);
  let loading = $state(false);
  let error = $state<string | null>(null);
  let selected = $state<JournalEvent | null>(null);
  let inspectorOpen = $state(false);

  const PAGE = 50;

  async function load(before?: number) {
    loading = true;
    error = null;
    try {
      const page = await getJson<{ events: JournalEvent[]; event_count: number }>('/api/project/intent-events', {
        project_id: projectId,
        intent_id: intentId,
        limit: PAGE,
        before_seq: before,
      });
      events = [...events, ...[...page.events].reverse()];
      total = page.event_count;
    } catch (failure) {
      error = describeError(failure);
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    void projectId;
    void intentId;
    untrack(() => {
      events = [];
      load();
    });
  });

  /** "work.added" → "Work added". */
  function eventLabel(name: string): string {
    const text = name.replace(/[._]/g, ' ');
    return text.charAt(0).toUpperCase() + text.slice(1);
  }

  function summary(event: JournalEvent): string {
    const p = event.payload;
    const pick = (k: string) => (typeof p[k] === 'string' ? (p[k] as string) : '');
    return (pick('title') || pick('requested_outcome') || pick('reason') || pick('detail') || pick('gate_id') || pick('work_id') || pick('attempt_id')).slice(0, 160);
  }
</script>

<section aria-labelledby="history-title">
  <h2 id="history-title">Journal history <span class="count num">{total}</span></h2>
  {#if error}<p class="error" role="status">History could not be read: {error}</p>{/if}
  {#if events.length}
    <ol class="events" reversed start={total}>
      {#each events as event (event.record_id)}
        <li>
          <button type="button" class="event" onclick={() => { selected = event; inspectorOpen = true; }}>
            <span class="name">{eventLabel(event.event)}</span>
            <span class="what">{summary(event)}</span>
            <time datetime={new Date(event.timestamp).toISOString()}>{absoluteTime(event.timestamp)}</time>
          </button>
        </li>
      {/each}
    </ol>
  {:else if !loading && !error}
    <p class="muted">No events.</p>
  {/if}
  {#if loading}<p class="muted" aria-busy="true">Reading the journal…</p>{/if}
  {#if events.length < total && !loading}
    <p><button type="button" class="button" onclick={() => load(events[events.length - 1].seq)}>Load older events</button></p>
  {/if}
</section>

<Inspector bind:open={inspectorOpen} title="Journal record">
  {#if selected}
    <dl class="facts">
      <dt>Event</dt>
      <dd><code>{selected.event}</code></dd>
      <dt>Sequence</dt>
      <dd class="num">{selected.seq}</dd>
      <dt>Record</dt>
      <dd><span class="id">{selected.record_id}</span></dd>
      <dt>Actor</dt>
      <dd title={selected.actor}>{actorLabel(selected.actor)}</dd>
      <dt>Time</dt>
      <dd>{absoluteTime(selected.timestamp)}</dd>
    </dl>
    <pre class="payload">{JSON.stringify(selected.payload, null, 2)}</pre>
  {/if}
</Inspector>

<style>
  section {
    margin-top: var(--space-5);
    display: grid;
    gap: var(--space-3);
  }

  .count {
    color: var(--color-text-muted);
    font-weight: 400;
    margin-left: var(--space-1);
  }

  .events {
    margin: 0;
    padding: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    list-style: none;
  }

  .events li + li {
    border-top: 1px solid var(--color-border);
  }

  .event {
    width: 100%;
    display: grid;
    grid-template-columns: 12rem minmax(0, 1fr) auto;
    gap: var(--space-3);
    padding: var(--space-2) var(--space-4);
    border: none;
    background: transparent;
    color: inherit;
    font: inherit;
    font-size: var(--text-sm);
    text-align: left;
    cursor: pointer;
  }

  .event:hover {
    background: var(--color-surface);
  }

  .what {
    color: var(--color-text-muted);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  time {
    color: var(--color-text-ambient);
    white-space: nowrap;
  }

  @media (max-width: 40rem) {
    .event {
      grid-template-columns: minmax(0, 1fr);
      gap: var(--space-1);
    }
  }

  .muted {
    color: var(--color-text-muted);
  }

  .error {
    color: var(--color-danger);
  }

  .facts {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: var(--space-2) var(--space-4);
    margin: 0 0 var(--space-4);
  }

  dt {
    color: var(--color-text-muted);
  }

  dd {
    margin: 0;
    min-width: 0;
  }

  .payload {
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    background: var(--color-surface);
    padding: var(--space-3);
    border-radius: var(--radius-sm);
    border: 1px solid var(--color-border);
  }
</style>
