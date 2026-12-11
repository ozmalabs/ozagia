<script lang="ts">
  import { describeError, getJson } from '../lib/api';
  import { fieldText, nodeIdOf, VIEW_LABELS } from '../lib/research';
  import type { ResearchView as View } from '../lib/types';
  import Alert from './Alert.svelte';
  import EmptyState from './EmptyState.svelte';

  /** One recorded research view. Cells that name a record open it through onopen. */
  let {
    projectId,
    investigationId,
    view,
    onopen,
  }: { projectId: string; investigationId: string; view: string; onopen: (nodeId: string) => void } = $props();

  type Load = { status: 'loading' } | { status: 'ready'; data: View } | { status: 'error'; message: string };
  let load = $state<Load>({ status: 'loading' });

  $effect(() => {
    const project = projectId;
    const investigation = investigationId;
    const name = view;
    load = { status: 'loading' };
    let cancelled = false;
    getJson<View>('/api/research/view', { project_id: project, investigation, view: name })
      .then((data) => {
        if (!cancelled) load = { status: 'ready', data };
      })
      .catch((error) => {
        if (!cancelled) load = { status: 'error', message: describeError(error) };
      });
    return () => {
      cancelled = true;
    };
  });

  function cell(value: unknown): string {
    if (Array.isArray(value)) return value.length ? value.map((item) => fieldText(item)).join(', ') : '—';
    return fieldText(value);
  }

  function summaryFacts(summary: Record<string, unknown>): [string, string][] {
    return Object.entries(summary)
      .filter(([key, value]) => key !== 'row_count' && (typeof value !== 'object' || value === null))
      .map(([key, value]) => [key.replace(/_/g, ' '), fieldText(value)]);
  }
</script>

{#if load.status === 'loading'}
  <p class="muted" aria-busy="true">Reading the recorded {VIEW_LABELS[view] ?? view} view…</p>
{:else if load.status === 'error'}
  <Alert urgent title="This view could not be read"><p>{load.message}</p></Alert>
{:else}
  {@const model = load.data}
  <div class="view">
    <p class="note" role="note">{model.note} Truth is not assessed by this view.</p>

    {#if summaryFacts(model.summary).length}
      <dl class="facts num">
        {#each summaryFacts(model.summary) as [label, value] (label)}
          <dt>{label}</dt>
          <dd>{value}</dd>
        {/each}
      </dl>
    {/if}

    {#if model.rows.length === 0}
      <EmptyState title="Nothing recorded for this view yet">
        <p>The investigation has no records that this view projects.</p>
      </EmptyState>
    {:else}
      <div class="scroll">
        <table>
          <thead>
            <tr>
              {#each model.columns as column (column.key)}
                <th scope="col">{column.label}</th>
              {/each}
            </tr>
          </thead>
          <tbody>
            {#each model.rows as row, index (index)}
              <tr>
                {#each model.columns as column (column.key)}
                  {@const value = row[column.key]}
                  {@const nodeId = nodeIdOf(column.key, value)}
                  <td>
                    {#if nodeId}
                      <button type="button" class="link id" onclick={() => onopen(nodeId)}>{nodeId}</button>
                    {:else}
                      <span class:id={column.key.endsWith('_id')}>{cell(value)}</span>
                    {/if}
                  </td>
                {/each}
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
    {/if}

    {#if model.omitted.rows > 0}
      <p class="note warn">{model.omitted.rows} more rows exist and are not shown (the limit is {model.omitted.limit}).</p>
    {/if}

    <details class="detail">
      <summary>Not assessed by this view ({model.not_assessed.length})</summary>
      <ul>
        {#each model.not_assessed as item (item)}
          <li>{item}</li>
        {/each}
      </ul>
    </details>
    <details class="detail">
      <summary>Provenance</summary>
      <pre>{JSON.stringify(model.provenance, null, 2)}</pre>
    </details>
  </div>
{/if}

<style>
  .view {
    display: grid;
    gap: var(--space-4);
  }

  .muted,
  .note {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .warn {
    color: var(--color-text);
  }

  .facts {
    display: grid;
    grid-template-columns: max-content minmax(0, 1fr);
    gap: var(--space-1) var(--space-4);
    margin: 0;
  }

  dt {
    color: var(--color-text-muted);
    text-transform: capitalize;
  }

  dd {
    margin: 0;
    overflow-wrap: anywhere;
  }

  .scroll {
    overflow-x: auto;
  }

  table {
    width: 100%;
    border-collapse: collapse;
    font-size: var(--text-sm);
  }

  th,
  td {
    text-align: left;
    padding: var(--space-2) var(--space-3);
    border-bottom: 1px solid var(--color-border);
    vertical-align: top;
    overflow-wrap: anywhere;
  }

  th {
    color: var(--color-text-muted);
    font-weight: 600;
  }

  .link {
    background: none;
    border: none;
    padding: 0;
    color: var(--color-text);
    text-decoration: underline;
    cursor: pointer;
    font: inherit;
  }

  .detail summary {
    cursor: pointer;
    color: var(--color-text-muted);
  }

  .detail pre {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-size: var(--text-sm);
  }
</style>
