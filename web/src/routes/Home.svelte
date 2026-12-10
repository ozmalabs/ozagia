<script lang="ts">
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Row from '../components/Row.svelte';
  import { href } from '../lib/routes';
  import { summary } from '../lib/site.svelte';
</script>

<h1 tabindex="-1">Needs you</h1>

<EmptyState title="The ranked inbox arrives in the next phase">
  <p>
    Decisions, failed attempts and drafts that need you will be listed here, most urgent first. Until then, open a
    project to see its goals.
  </p>
</EmptyState>

<section aria-labelledby="home-projects">
  <h2 id="home-projects">Projects</h2>
  {#if summary.value.status === 'ready'}
    <ul class="list">
      {#each summary.value.data.projects as project (project.id)}
        <Row title={project.name} href={href.project(project.id)} level="ambient">
          {#snippet status()}
            {#if project.journal === 'absent'}<Chip label="No journal yet" />{/if}
            {#if project.journal === 'unavailable'}<Chip label="Unavailable" tone="danger" />{/if}
          {/snippet}
        </Row>
      {/each}
    </ul>
  {:else if summary.value.status === 'error'}
    <p class="muted">Projects could not be read: {summary.value.message}</p>
  {:else}
    <p class="muted" aria-busy="true">Reading projects…</p>
  {/if}
</section>

<style>
  section {
    margin-top: var(--space-5);
    display: grid;
    gap: var(--space-3);
  }

  .list {
    margin: 0;
    padding: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    overflow: hidden;
  }

  .muted {
    color: var(--color-text-muted);
  }
</style>
