<script lang="ts">
  import { untrack } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import GoalRow from '../components/GoalRow.svelte';
  import Inspector from '../components/Inspector.svelte';
  import Row from '../components/Row.svelte';
  import GatePolicy from '../components/ops/GatePolicy.svelte';
  import ProjectAdmin, { type AdminMode } from '../components/ops/ProjectAdmin.svelte';
  import { navigate } from '../lib/router.svelte';
  import { href } from '../lib/routes';
  import { loadRegistry, registry } from '../lib/registry.svelte';
  import { absoluteTime, plural } from '../lib/format';
  import { rememberProject } from '../lib/place';
  import { restorePlace } from '../lib/router.svelte';
  import { canWrite, loadProject, loadSummary, projects, summary } from '../lib/site.svelte';
  import type { IntentRow } from '../lib/types';

  let { projectId, oncompose }: { projectId: string; oncompose: () => void } = $props();

  let inspectorOpen = $state(false);
  let adminOpen = $state(false);
  let adminMode = $state<AdminMode>('update');
  let goalQuery = $state('');
  let decisionsOnly = $state(false);
  const registryRow = $derived(registry.rows?.find((row) => row.project_id === projectId) ?? null);

  function admin(mode: AdminMode) {
    adminMode = mode;
    adminOpen = true;
  }

  async function changed() {
    await Promise.all([loadRegistry(), loadSummary(true)]);
    if (adminMode === 'archive') navigate(href.projects());
    else loadProject(projectId, true);
  }
  const entry = $derived(projects[projectId]);
  const registered = $derived(
    summary.value.status === 'ready' ? summary.value.data.projects.find((p) => p.id === projectId) : undefined,
  );
  const name = $derived(entry?.status === 'ready' ? entry.data.project.name : (registered?.name ?? projectId));

  // Reload whenever the project changes; reading the cache must not re-run this.
  $effect(() => {
    const id = projectId;
    untrack(() => {
      rememberProject(id);
      loadProject(id).then(restorePlace);
      if (registry.rows === null) loadRegistry();
    });
  });

  /** Goals needing a decision first, then the most recently changed. */
  function ordered(rows: IntentRow[]): IntentRow[] {
    return [...rows].sort(
      (a, b) => Number(!!b.pending_decision) - Number(!!a.pending_decision) || b.updated_at - a.updated_at,
    );
  }

  function matching(rows: IntentRow[]): IntentRow[] {
    const query = goalQuery.trim().toLocaleLowerCase();
    return ordered(rows.filter((row) => (!decisionsOnly || !!row.pending_decision) &&
      `${row.requested_outcome} ${row.intent_id}`.toLocaleLowerCase().includes(query)));
  }
</script>

<header class="head">
  <h1 tabindex="-1">{name}</h1>
  <div class="tools">
    {#if canWrite() && registryRow}
      <button type="button" class="button" data-variant="quiet" onclick={() => admin('update')}>Edit project</button>
      <button type="button" class="button" data-variant="quiet" onclick={() => admin('archive')}>Archive</button>
    {/if}
    {#if entry?.status === 'ready'}
      <button type="button" class="button" data-variant="quiet" onclick={() => (inspectorOpen = true)}>Source details</button>
    {/if}
  </div>
</header>

{#if !entry || entry.status === 'loading' || entry.status === 'idle'}
  <p class="muted" aria-busy="true">Reading the project's journal…</p>
{:else if entry.status === 'error'}
  <Alert urgent title="This project could not be read">
    <p>{entry.message}</p>
  </Alert>
  <p><button type="button" class="button" onclick={() => loadProject(projectId, true)}>Try again</button></p>
{:else if entry.status === 'ready'}
  {@const detail = entry.data}
  {#if detail.error}
    <Alert urgent title="This project's journal is unavailable">
      <p>{detail.error}</p>
    </Alert>
  {:else if detail.source.journal_state === 'absent'}
    <EmptyState title="No goals yet">
      <p>This project has no outcomes journal. Saving its first goal creates one.</p>
      {#snippet action()}
        {#if canWrite()}<button type="button" class="button" onclick={oncompose}>Describe a goal</button>{/if}
      {/snippet}
    </EmptyState>
  {:else}
    <section aria-labelledby="project-goals">
      <h2 id="project-goals">Goals <span class="count num">{detail.linked_intents.length}</span></h2>
      {#if detail.linked_intents.length || detail.standalone_intents.length}
        <div class="filters">
          <label>Find a goal <input type="search" bind:value={goalQuery} /></label>
          <label><input type="checkbox" bind:checked={decisionsOnly} /> Needs a decision</label>
        </div>
      {/if}
      {#if detail.linked_intents.length}
        {@const goals = matching(detail.linked_intents)}
        {#if goals.length}
          <ul class="list">
            {#each goals as goal (goal.intent_id)}<GoalRow {goal} {projectId} />{/each}
          </ul>
        {:else}<p role="status">No linked goals match these filters.</p>{/if}
      {:else}
        <EmptyState title="No goals are linked to this project" headingLevel={3}>
          {#if canWrite()}<p>Describe one in the composer below.</p>{/if}
        </EmptyState>
      {/if}
    </section>

    <GatePolicy {projectId} />

    {@render recentActivity(detail.linked_intents)}

    {#if detail.standalone_intents.length}
      {@const goals = matching(detail.standalone_intents)}
      <details class="standalone">
        <summary>
          Not linked to this project <span class="num">({detail.standalone_intents.length})</span>
        </summary>
        <p class="muted">
          These goals are in the same journal but have no project link. Their location does not make them part of this
          project.
        </p>
        {#if goals.length}
          <ul class="list">
            {#each goals as goal (goal.intent_id)}<GoalRow {goal} {projectId} />{/each}
          </ul>
        {:else}<p role="status">No unlinked goals match these filters.</p>{/if}
      </details>
    {/if}
  {/if}

  <Inspector bind:open={inspectorOpen} title="Source details">
    <dl class="facts">
      <dt>Journal</dt>
      <dd>{detail.source.journal_state}</dd>
      {#if detail.source.cursor !== undefined}
        <dt>Cursor</dt>
        <dd class="num">{detail.source.cursor}</dd>
      {/if}
      {#if detail.source.checked_at}
        <dt>Read at</dt>
        <dd>{absoluteTime(Date.parse(detail.source.checked_at))}</dd>
      {/if}
      <dt>Snapshot</dt>
      <dd>{detail.source.stale_snapshot ? 'changed while it was read; refresh for a consistent view' : 'consistent'}</dd>
      <dt>Goals</dt>
      <dd>
        {plural(detail.linked_intents.length, 'linked goal')}, {plural(detail.standalone_intents.length, 'unlinked goal')}
      </dd>
    </dl>
    <p class="note">These views read the journal and never change it.</p>
  </Inspector>
{/if}

<ProjectAdmin bind:open={adminOpen} mode={adminMode} row={registryRow} ondone={changed} />

{#snippet recentActivity(goals: IntentRow[])}
  {@const recent = goals.filter((goal) => goal.last_event)
    .sort((a, b) => (b.last_event?.seq ?? 0) - (a.last_event?.seq ?? 0)).slice(0, 8)}
  {#if recent.length}
    <details class="standalone">
      <summary>Recent goal activity</summary>
      <p class="muted">Latest recorded change for each goal shown here. Open a goal’s history for the full record.</p>
      <ul class="list">
        {#each recent as goal (goal.intent_id)}
          <Row title={goal.requested_outcome} href={href.goal(projectId, goal.intent_id, 'history')}>
            {#snippet meta()}{goal.last_event?.event.replace(/[._]/g, ' ')} · {absoluteTime(goal.last_event?.timestamp ?? goal.updated_at)}{/snippet}
          </Row>
        {/each}
      </ul>
    </details>
  {/if}
{/snippet}

<style>
  .filters { display: flex; flex-wrap: wrap; align-items: end; gap: var(--space-3); }
  .filters label:first-child { display: grid; gap: var(--space-1); min-width: 0; }
  .filters input { max-width: 100%; min-width: 0; }
  .tools {
    display: flex;
    gap: var(--space-2);
  }

  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  section,
  .standalone {
    margin-top: var(--space-5);
    display: grid;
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
    overflow: hidden;
  }

  summary {
    cursor: pointer;
    color: var(--color-text-muted);
  }

  .muted {
    color: var(--color-text-muted);
    margin-top: var(--space-4);
  }

  .standalone .muted {
    margin-top: 0;
    font-size: var(--text-sm);
  }

  .facts {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: var(--space-2) var(--space-4);
    margin: 0;
  }

  dt {
    color: var(--color-text-muted);
  }

  dd {
    margin: 0;
    min-width: 0;
  }

  .note {
    margin-top: var(--space-4);
    color: var(--color-text-muted);
  }
</style>
