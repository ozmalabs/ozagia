<script lang="ts">
  import { onMount } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import { loadResearch, research } from '../lib/research.svelte';
  import { countsLine, filterListing, investigationTitle } from '../lib/research';
  import { href } from '../lib/routes';

  let query = $state('');

  onMount(() => {
    loadResearch();
  });

  const ready = $derived(research.value.status === 'ready' ? research.value.data : null);
  const projects = $derived(ready ? filterListing(ready.projects, query) : []);
  const total = $derived(ready ? ready.projects.reduce((sum, project) => sum + project.investigations.length, 0) : 0);
</script>

<h1 tabindex="-1">Research</h1>
<p class="lede">
  Investigations recorded in your projects. Open one from its title; you never need its ID. Each one can be linked to
  a goal, and its claims lead to their sources and evidence.
</p>

{#if research.value.status === 'idle' || research.value.status === 'loading'}
  <p class="muted" aria-busy="true">Reading investigations…</p>
{:else if research.value.status === 'error'}
  <Alert urgent title="Investigations could not be listed"><p>{research.value.message}</p></Alert>
{:else if total === 0}
  <EmptyState title="No investigations are recorded yet">
    <p>
      An investigation appears here once it is recorded in the research folder of a registered project. Its claims,
      sources, evidence and contradictions then show in its views.
    </p>
  </EmptyState>
{:else}
  <form class="search" role="search" onsubmit={(event) => event.preventDefault()}>
    <label for="research-search">Search investigations</label>
    <input
      id="research-search"
      type="search"
      bind:value={query}
      autocomplete="off"
      placeholder="Question, ID or linked goal"
      aria-describedby="research-search-hint"
    />
    <span id="research-search-hint" class="visually-hidden">Matches every word you type.</span>
  </form>

  {#if projects.length === 0}
    <p class="muted" role="status">No investigation matches “{query}”.</p>
  {/if}

  {#each projects as project, index (project.project_id)}
    <section class="project" aria-labelledby="project-{index}">
      <h2 id="project-{index}">{project.project_name}</h2>
      {#if project.links === 'unavailable'}
        <p class="note">The goals linked to these investigations could not be read. The investigations still show.</p>
      {/if}
      <ul class="list">
        {#each project.investigations as item (item.investigation_id)}
          <li>
            <a class="title" href={href.investigation(project.project_id, item.investigation_id)}>
              {investigationTitle(item)}
            </a>
            <span class="id">{item.investigation_id}</span>
            <p class="meta num">
              {countsLine(item.counts)}{item.mode ? ` · ${item.mode} mode` : ''}
            </p>
            <p class="chips">
              {#if item.counts.open_contradictions > 0}
                <Chip label={`${item.counts.open_contradictions} open contradiction${item.counts.open_contradictions === 1 ? '' : 's'} to review`} />
              {/if}
              {#if item.linked_goals.length === 0}
                <span class="muted">Not linked to a goal</span>
              {:else}
                <span class="muted">Linked to</span>
                {#each item.linked_goals as goal (goal.intent_id)}
                  <a class="goal" href={href.goalInvestigate(project.project_id, goal.intent_id)}>{goal.title}</a>
                {/each}
              {/if}
            </p>
          </li>
        {/each}
      </ul>
      {#if project.truncated}
        <p class="note">Only the first {project.limit} investigations are listed for this project.</p>
      {/if}
      {#if project.skipped_count > 0}
        <p class="note">
          {project.skipped_count} investigation file{project.skipped_count === 1 ? '' : 's'} could not be read and
          {project.skipped_count === 1 ? ' is' : ' are'} not listed.
        </p>
      {/if}
    </section>
  {/each}
  {#if ready?.projects_truncated}
    <p class="note" role="status">
      Only the first {ready.projects_limit} projects are listed here.
    </p>
  {/if}
{/if}

<style>
  .lede,
  .muted,
  .note {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    max-width: 60ch;
  }

  .search {
    display: grid;
    gap: var(--space-1);
    max-width: 32rem;
    margin: var(--space-4) 0;
  }

  .project {
    margin-top: var(--space-5);
    display: grid;
    gap: var(--space-2);
  }

  h2 {
    font-size: var(--text-lg);
    margin: 0;
  }

  .list {
    margin: 0;
    padding: 0;
    list-style: none;
    display: grid;
    gap: var(--space-3);
  }

  .list li {
    display: grid;
    gap: var(--space-1);
    padding-bottom: var(--space-3);
    border-bottom: 1px solid var(--color-border);
  }

  .title {
    font-weight: 600;
    color: var(--color-text);
    overflow-wrap: anywhere;
  }

  .meta {
    margin: 0;
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .chips {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2);
    margin: 0;
    font-size: var(--text-sm);
  }

  .goal {
    color: var(--color-text);
    text-decoration: underline;
  }
</style>
