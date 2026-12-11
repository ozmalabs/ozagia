<script lang="ts">
  import { href, INVESTIGATION_VIEWS, type InvestigationView } from '../lib/routes';
  import type { GoalPayload } from '../lib/types';
  import EmptyState from './EmptyState.svelte';
  import InvestigationLinks from './InvestigationLinks.svelte';
  import NodeInspector from './NodeInspector.svelte';
  import ResearchView from './ResearchView.svelte';
  import ViewTabs from './ViewTabs.svelte';

  /** The Investigate lens: the goal's linked investigations, read through the six research views. */
  let {
    goal,
    investigationId,
    view,
    onchanged,
  }: {
    goal: GoalPayload;
    investigationId?: string;
    view?: InvestigationView;
    onchanged: (message: string) => void;
  } = $props();

  let inspectorOpen = $state(false);
  let target = $state<{ id: string } | null>(null);
  const linked = $derived(goal.investigations.find((item) => item.investigation_id === investigationId) ?? null);
  const active = $derived<InvestigationView>(view && INVESTIGATION_VIEWS.includes(view) ? view : 'library');

  function openRecord(id: string) {
    target = { id };
    inspectorOpen = true;
  }
</script>

<InvestigationLinks {goal} {onchanged} />

{#if investigationId && linked}
  {#if linked.available}
    <section class="reading" aria-labelledby="reading-heading">
      <h2 id="reading-heading">{linked.question?.trim() || linked.investigation_id}</h2>
      <ViewTabs
        current={active}
        hrefFor={(name) => href.goalInvestigate(goal.project_id, goal.intent_id, linked.investigation_id, name)}
      />
      <div class="view-body">
        <ResearchView
          projectId={goal.project_id}
          investigationId={linked.investigation_id}
          view={active}
          onopen={openRecord}
        />
      </div>
    </section>
    <NodeInspector
      bind:open={inspectorOpen}
      projectId={goal.project_id}
      investigationId={linked.investigation_id}
      {target}
    />
  {:else}
    <EmptyState title="This investigation cannot be read right now">
      <p>Its file is still linked to the goal. Check the project's research folder, or unlink it.</p>
    </EmptyState>
  {/if}
{:else if investigationId}
  <EmptyState title="This investigation is not linked to this goal">
    <p>Link it above to read its views here.</p>
  </EmptyState>
{:else}
  <p class="muted">Choose a linked investigation to read its library, evidence and other views.</p>
{/if}

<style>
  .reading {
    display: grid;
    gap: var(--space-3);
    margin-top: var(--space-5);
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
    overflow-wrap: anywhere;
  }

  .view-body {
    padding-top: var(--space-2);
  }

  .muted {
    color: var(--color-text-muted);
    margin-top: var(--space-4);
  }
</style>
