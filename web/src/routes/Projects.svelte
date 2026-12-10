<script lang="ts">
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Row from '../components/Row.svelte';
  import { href } from '../lib/routes';
  import { loadSummary, summary } from '../lib/site.svelte';
</script>

<h1 tabindex="-1">Projects</h1>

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

<style>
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
