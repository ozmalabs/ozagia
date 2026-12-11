<script lang="ts">
  import { untrack } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import NodeInspector from '../components/NodeInspector.svelte';
  import ResearchView from '../components/ResearchView.svelte';
  import ViewTabs from '../components/ViewTabs.svelte';
  import { describeError, getJson } from '../lib/api';
  import { countsLine, investigationTitle } from '../lib/research';
  import { href, type InvestigationView } from '../lib/routes';
  import { rememberProject } from '../lib/place';
  import type { InvestigationItemResponse, InvestigationSummary } from '../lib/types';

  let { projectId, investigationId, view }: { projectId: string; investigationId: string; view: InvestigationView } =
    $props();

  type Load =
    | { status: 'loading' }
    | { status: 'ready'; item: InvestigationSummary | null; projectName: string; role: string | null }
    | { status: 'error'; message: string; code?: string };
  let load = $state<Load>({ status: 'loading' });
  let inspectorOpen = $state(false);
  let target = $state<{ id: string } | null>(null);

  $effect(() => {
    const project = projectId;
    const investigation = investigationId;
    untrack(() => {
      rememberProject(project);
      load = { status: 'loading' };
    });
    let cancelled = false;
    // One investigation's header, not the project listing.
    getJson<InvestigationItemResponse>('/api/research/investigation', {
      project_id: project,
      investigation,
    })
      .then((response) => {
        if (cancelled) return;
        load = {
          status: 'ready',
          item: response.investigation,
          projectName: response.project_name,
          role: response.role,
        };
      })
      .catch((error) => {
        if (cancelled) return;
        const code = (error as { code?: string }).code;
        if (code === 'missing_investigation') {
          load = { status: 'ready', item: null, projectName: project, role: null };
          return;
        }
        load = { status: 'error', message: describeError(error), code };
      });
    return () => {
      cancelled = true;
    };
  });

  function openRecord(id: string) {
    target = { id };
    inspectorOpen = true;
  }
</script>

{#if load.status === 'loading'}
  <p class="crumb">{projectId}</p>
  <h1 tabindex="-1">Investigation</h1>
  <p class="muted" aria-busy="true">Reading the investigation…</p>
{:else if load.status === 'error'}
  <p class="crumb"><a href={href.research()}>Research</a></p>
  <h1 tabindex="-1">Investigation</h1>
  {#if load.code === 'signin_required'}
    <Alert title="Sign in to read this investigation"><p>{load.message}</p></Alert>
  {:else}
    <Alert urgent title="This investigation could not be read"><p>{load.message}</p></Alert>
  {/if}
{:else if !load.item}
  <p class="crumb"><a href={href.research()}>Research</a></p>
  <h1 tabindex="-1">Investigation not found</h1>
  <EmptyState title="No investigation with this ID is in this project">
    <p>It may be in another project, or it has not been recorded yet. The Research list shows what is available.</p>
    {#snippet action()}<a class="button" href={href.research()}>Back to Research</a>{/snippet}
  </EmptyState>
{:else}
  {@const item = load.item}
  <p class="crumb"><a href={href.project(projectId)}>{load.projectName}</a> · <a href={href.research()}>Research</a></p>
  <h1 tabindex="-1" class="title">{investigationTitle(item)}</h1>
  <header class="head">
    <p class="meta">
      {#if item.mode}<Chip label={`${item.mode} mode`} />{/if}
      <span class="num">{countsLine(item.counts)}</span>
      {#if item.counts.open_contradictions > 0}
        <Chip label={`${item.counts.open_contradictions} open contradiction${item.counts.open_contradictions === 1 ? '' : 's'} to review`} />
      {/if}
    </p>
    <p class="linked">
      {#if item.linked_goals.length === 0}
        <span class="muted">Not linked to a goal. It stands as its own scope.</span>
      {:else}
        <span class="muted">Linked to</span>
        {#each item.linked_goals as goal (goal.intent_id)}
          <a href={href.goalInvestigate(projectId, goal.intent_id, item.investigation_id, view)}>{goal.title}</a>
        {/each}
      {/if}
    </p>
    <p class="id-line"><span class="muted">Investigation ID</span> <span class="id">{item.investigation_id}</span></p>
  </header>

  <ViewTabs current={view} hrefFor={(name) => href.investigation(projectId, investigationId, name)} />
  <div class="body">
    <ResearchView {projectId} investigationId={item.investigation_id} {view} onopen={openRecord} />
  </div>
  <NodeInspector bind:open={inspectorOpen} {projectId} investigationId={item.investigation_id} {target} />
{/if}

<style>
  .crumb,
  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .title {
    overflow-wrap: anywhere;
    margin-bottom: var(--space-3);
  }

  .head {
    display: grid;
    gap: var(--space-2);
    margin-bottom: var(--space-4);
  }

  .meta,
  .linked,
  .id-line {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-3);
    align-items: center;
    margin: 0;
    font-size: var(--text-sm);
  }

  .linked a {
    color: var(--color-text);
    text-decoration: underline;
  }

  .body {
    padding-top: var(--space-4);
  }
</style>
