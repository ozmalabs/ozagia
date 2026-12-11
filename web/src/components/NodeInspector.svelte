<script lang="ts">
  import { describeError, getJson } from '../lib/api';
  import { fieldText, nodeTypeLabel } from '../lib/research';
  import type { ResearchNodeDetail } from '../lib/types';
  import Alert from './Alert.svelte';
  import Chip from './Chip.svelte';
  import Inspector from './Inspector.svelte';

  /**
   * One research record and its typed neighbours. Opening a neighbour adds it
   * to a trail, so claim → source → evidence stays in this drawer with a Back
   * action. A new `target` object always starts a fresh trail.
   */
  let {
    open = $bindable(false),
    projectId,
    investigationId,
    target,
  }: { open?: boolean; projectId: string; investigationId: string; target: { id: string } | null } = $props();

  let trail = $state<string[]>([]);
  type Load = { status: 'loading' } | { status: 'ready'; data: ResearchNodeDetail } | { status: 'error'; message: string };
  let detail = $state<Load>({ status: 'loading' });
  const current = $derived(trail.length ? trail[trail.length - 1] : null);
  const HIDDEN = new Set(['id', 'type', 'created_at', 'updated_at']);

  $effect(() => {
    const next = target;
    if (next) trail = [next.id];
  });

  $effect(() => {
    if (!open) trail = [];
  });

  $effect(() => {
    const node = current;
    if (!node) return;
    const project = projectId;
    const investigation = investigationId;
    detail = { status: 'loading' };
    let cancelled = false;
    getJson<ResearchNodeDetail>('/api/research/node', { project_id: project, investigation, node })
      .then((data) => {
        if (!cancelled) detail = { status: 'ready', data };
      })
      .catch((error) => {
        if (!cancelled) detail = { status: 'error', message: describeError(error) };
      });
    return () => {
      cancelled = true;
    };
  });

  function openNeighbour(id: string) {
    trail = [...trail, id];
  }

  function back() {
    trail = trail.slice(0, -1);
  }

  function edgeWording(type: string, direction: 'in' | 'out'): string {
    return `${type.replace(/_/g, ' ')} ${direction === 'out' ? 'to' : 'from'}`;
  }

  function groups(model: ResearchNodeDetail): [string, ResearchNodeDetail['neighbours']][] {
    const byKey = new Map<string, ResearchNodeDetail['neighbours']>();
    for (const neighbour of model.neighbours) {
      const key = `${neighbour.edge_type}\u0000${neighbour.direction}`;
      byKey.set(key, [...(byKey.get(key) ?? []), neighbour]);
    }
    return [...byKey.entries()].map(([key, items]) => {
      const [type, direction] = key.split('\u0000');
      return [edgeWording(type, direction as 'in' | 'out'), items];
    });
  }
</script>

<Inspector bind:open title="Research record">
  {#if trail.length > 1}
    <p class="trail">
      <button type="button" class="button" data-variant="quiet" onclick={back}>Back</button>
      <span class="muted">Record {trail.length} in this trail</span>
    </p>
  {/if}

  {#if detail.status === 'loading'}
    <p class="muted" aria-busy="true">Reading the record…</p>
  {:else if detail.status === 'error'}
    <Alert urgent title="This record could not be read"><p>{detail.message}</p></Alert>
  {:else}
    {@const model = detail.data}
    <header class="record">
      <Chip label={nodeTypeLabel(model.node.type)} />
      <h3>{model.node.label}</h3>
      <span class="id">{model.node.id}</span>
    </header>

    <dl class="fields">
      {#each Object.entries(model.node.fields).filter(([key]) => !HIDDEN.has(key)) as [key, value] (key)}
        <dt>{key.replace(/_/g, ' ')}</dt>
        <dd>{fieldText(value)}</dd>
      {/each}
    </dl>
    {#if model.node.truncated}
      <p class="muted">Some long text is shortened here. The research file holds the full record.</p>
    {/if}

    <section aria-labelledby="neighbours-heading">
      <h4 id="neighbours-heading">Connected records ({model.neighbour_count})</h4>
      {#if model.neighbours.length === 0}
        <p class="muted">No recorded edges join this record.</p>
      {/if}
      {#each groups(model) as [wording, items] (wording)}
        <h5>{wording}</h5>
        <ul class="neighbours">
          {#each items as neighbour (neighbour.edge_id)}
            <li>
              <button type="button" class="link" onclick={() => openNeighbour(neighbour.node.id)}>
                <span class="kind">{nodeTypeLabel(neighbour.node.type)}</span>
                <span>{neighbour.node.label}</span>
              </button>
            </li>
          {/each}
        </ul>
      {/each}
      {#if model.omitted.neighbours > 0}
        <p class="muted">{model.omitted.neighbours} more connections are not shown.</p>
      {/if}
    </section>

    <p class="muted note">{model.note} Truth is not assessed by this view.</p>
    <details>
      <summary>Not assessed ({model.not_assessed.length})</summary>
      <ul>
        {#each model.not_assessed as item (item)}
          <li>{item}</li>
        {/each}
      </ul>
    </details>
  {/if}
</Inspector>

<style>
  .trail {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    margin: 0 0 var(--space-3);
  }

  .record {
    display: grid;
    gap: var(--space-2);
    justify-items: start;
    margin-bottom: var(--space-3);
  }

  .record h3 {
    margin: 0;
    overflow-wrap: anywhere;
  }

  .fields {
    display: grid;
    grid-template-columns: max-content minmax(0, 1fr);
    gap: var(--space-1) var(--space-4);
    margin: 0 0 var(--space-4);
  }

  dt {
    color: var(--color-text-muted);
    text-transform: capitalize;
  }

  dd {
    margin: 0;
    overflow-wrap: anywhere;
  }

  h4,
  h5 {
    margin: var(--space-3) 0 var(--space-1);
  }

  h5 {
    color: var(--color-text-muted);
    font-weight: 600;
  }

  .neighbours {
    margin: 0;
    padding: 0;
    list-style: none;
    display: grid;
    gap: var(--space-1);
  }

  .link {
    display: flex;
    gap: var(--space-2);
    align-items: baseline;
    width: 100%;
    text-align: left;
    background: none;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    padding: var(--space-2) var(--space-3);
    color: var(--color-text);
    font: inherit;
    cursor: pointer;
  }

  .link:hover {
    background: var(--color-surface);
  }

  .kind {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    white-space: nowrap;
  }

  .muted,
  .note {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
