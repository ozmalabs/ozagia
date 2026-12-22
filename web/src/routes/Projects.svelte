<script lang="ts">
  import { onMount } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import ProjectAdmin, { type AdminMode, type RegistryRow } from '../components/ops/ProjectAdmin.svelte';
  import { loadRegistry, registry } from '../lib/registry.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Row from '../components/Row.svelte';
  import { href } from '../lib/routes';
  import { canWrite, loadSummary, summary } from '../lib/site.svelte';

  let adminOpen = $state(false);
  let adminMode = $state<AdminMode>('add');
  let adminRow = $state<RegistryRow | null>(null);
  const archived = $derived(registry.rows?.filter((row) => row.state !== 'active') ?? []);

  onMount(loadRegistry);

  function admin(mode: AdminMode, row: RegistryRow | null = null) {
    adminMode = mode;
    adminRow = row;
    adminOpen = true;
  }

  async function changed() {
    await Promise.all([loadRegistry(), loadSummary(true)]);
  }
</script>

<header class="head">
  <h1 tabindex="-1">Projects</h1>
  <a class="button" href={href.operations()}>Worker activity graph</a>
  {#if canWrite() && registry.managed}
    <button type="button" class="button" onclick={() => admin('add')}>Add a project</button>
  {/if}
</header>

{#if summary.value.status === 'ready'}
  {#if summary.value.data.projects.length}
    <ul class="list">
      {#each summary.value.data.projects as project (project.id)}
        <Row title={project.name} href={href.project(project.id)}>
          {#snippet meta()}<span class="id">{project.id}</span>{/snippet}
          {#snippet status()}
            {#if project.journal === 'absent'}<Chip label="No journal yet" />{/if}
            {#if project.journal === 'unavailable'}<Chip label="Unavailable" tone="danger" />{/if}
          {/snippet}
        </Row>
      {/each}
    </ul>
  {:else}
    <EmptyState title="No projects are registered">
      <p>Register a repository with <code>ozagia project add</code>, then refresh this page.</p>
    </EmptyState>
  {/if}
{:else if summary.value.status === 'error'}
  <Alert urgent title="Projects could not be read">
    <p>{summary.value.message}</p>
  </Alert>
  <p><button type="button" class="button" onclick={() => loadSummary(true)}>Try again</button></p>
{:else}
  <p class="muted" aria-busy="true">Reading projects…</p>
{/if}

{#if archived.length}
  <details class="archived">
    <summary>Archived <span class="num">({archived.length})</span></summary>
    <ul class="list">
      {#each archived as row (row.project_id)}
        <Row title={row.name} level="ambient">
          {#snippet meta()}<span class="id">{row.project_id}</span>{/snippet}
          {#snippet action()}
            {#if canWrite()}
              <button type="button" class="button" onclick={() => admin('restore', row)}>Restore<span class="visually-hidden">: {row.name}</span></button>
            {/if}
          {/snippet}
        </Row>
      {/each}
    </ul>
  </details>
{/if}

<ProjectAdmin bind:open={adminOpen} mode={adminMode} row={adminRow} ondone={changed} />

<style>
  .head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-3);
  }

  .archived {
    margin-top: var(--space-5);
    display: grid;
    gap: var(--space-3);
  }

  .archived summary {
    cursor: pointer;
    color: var(--color-text-muted);
  }

  .list {
    margin: var(--space-4) 0 0;
    padding: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    overflow: hidden;
  }

  .muted {
    color: var(--color-text-muted);
    margin-top: var(--space-4);
  }
</style>
