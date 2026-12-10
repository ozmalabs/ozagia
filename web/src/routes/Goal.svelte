<script lang="ts">
  import { untrack } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Inspector from '../components/Inspector.svelte';
  import Row from '../components/Row.svelte';
  import { absoluteTime, relativeTime, stateLabel } from '../lib/format';
  import { rememberProject } from '../lib/place';
  import { href } from '../lib/routes';
  import { restorePlace } from '../lib/router.svelte';
  import { loadProject, projects } from '../lib/site.svelte';

  let { projectId, intentId }: { projectId: string; intentId: string } = $props();

  let inspectorOpen = $state(false);
  const entry = $derived(projects[projectId]);
  const detail = $derived(entry?.status === 'ready' ? entry.data : null);
  const found = $derived.by(() => {
    if (!detail) return null;
    const linked = detail.linked_intents.find((g) => g.intent_id === intentId);
    if (linked) return { goal: linked, linked: true };
    const standalone = detail.standalone_intents.find((g) => g.intent_id === intentId);
    return standalone ? { goal: standalone, linked: false } : null;
  });

  $effect(() => {
    const id = projectId;
    untrack(() => {
      rememberProject(id);
      // Reuse a loaded project; the project page refreshes it.
      if (projects[id]?.status !== 'ready') loadProject(id).then(restorePlace);
      else restorePlace();
    });
  });
</script>

<p class="crumb"><a href={href.project(projectId)}>{detail?.project.name ?? projectId}</a></p>

{#if !entry || entry.status === 'loading' || entry.status === 'idle'}
  <h1 tabindex="-1">Goal</h1>
  <p class="muted" aria-busy="true">Reading the project's journal…</p>
{:else if entry.status === 'error'}
  <h1 tabindex="-1">Goal</h1>
  <Alert urgent title="This goal could not be read">
    <p>{entry.message}</p>
  </Alert>
{:else if !found}
  <h1 tabindex="-1">Goal not found</h1>
  <EmptyState title="This project's journal has no goal with this ID">
    <p>It may belong to another project, or the link may be mistyped.</p>
    {#snippet action()}<a class="button" href={href.project(projectId)}>Back to the project</a>{/snippet}
  </EmptyState>
{:else}
  {@const goal = found.goal}
  {@const state = stateLabel(goal.state)}
  <header class="head">
    <h1 tabindex="-1">{goal.requested_outcome}</h1>
    <p class="meta">
      <Chip label={state.label} tone={state.tone} />
      {#if goal.pending_decision}<Chip label="Decision needed" tone="act" />{/if}
      {#if goal.blocker}<Chip label="Blocked" tone="danger" />{/if}
      {#if !found.linked}<Chip label="Not linked to this project" />{/if}
      <span>
        Updated <time datetime={new Date(goal.updated_at).toISOString()} title={absoluteTime(goal.updated_at)}
          >{relativeTime(goal.updated_at)}</time
        >
      </span>
      {#if goal.criteria_summary?.total}
        <span class="num">{goal.criteria_summary.satisfied} of {goal.criteria_summary.total} criteria met</span>
      {/if}
    </p>
    <button type="button" class="button" data-variant="quiet" onclick={() => (inspectorOpen = true)}>Provenance</button>
  </header>

  <section aria-labelledby="goal-work">
    <h2 id="goal-work">Work</h2>
    {#if goal.work?.length}
      {@const total = Object.values(goal.work_summary?.by_state ?? {}).reduce((sum, n) => sum + n, 0)}
      {#if total > goal.work.length}
        <p class="muted">Showing {goal.work.length} of {total} work items. The classic console lists them all.</p>
      {/if}
      <ul class="list">
        {#each goal.work as item (item.work_id)}
          {@const workState = stateLabel(item.state)}
          <Row title={item.title} level={item.state === 'completed' || item.state === 'cancelled' ? 'ambient' : 'aware'}>
            {#snippet status()}
              {#if item.blocked_by?.length}<Chip label="Waiting on {item.blocked_by.length}" tone="danger" />{/if}
              <Chip label={workState.label} tone={workState.tone} />
            {/snippet}
          </Row>
        {/each}
      </ul>
    {:else}
      <p class="muted">No work has been planned for this goal.</p>
    {/if}
  </section>

  <p class="next">
    Planning, attempts, evidence and decisions for this goal are in the <a href="/classic">classic console</a> until
    the goal view gains them.
  </p>

  <Inspector bind:open={inspectorOpen} title="Provenance">
    <dl class="facts">
      <dt>Goal ID</dt>
      <dd><span class="id">{goal.intent_id}</span></dd>
      <dt>Revision</dt>
      <dd class="num">{goal.revision}</dd>
      <dt>Revision hash</dt>
      <dd><span class="id" title={goal.revision_hash}>{goal.revision_hash}</span></dd>
      {#if goal.last_event}
        <dt>Last event</dt>
        <dd>
          <code>{goal.last_event.event}</code> at seq <span class="num">{goal.last_event.seq}</span>,
          {absoluteTime(goal.last_event.timestamp)}
        </dd>
      {/if}
      {#each goal.project_links ?? [] as link (link.link_id)}
        <dt>Project link</dt>
        <dd><span class="id">{link.project_id}</span> · record <span class="id">{link.record_id}</span></dd>
      {/each}
      {#if detail?.source.cursor !== undefined}
        <dt>Journal cursor</dt>
        <dd class="num">{detail.source.cursor}</dd>
      {/if}
    </dl>
  </Inspector>
{/if}

<style>
  .crumb {
    font-size: var(--text-sm);
    color: var(--color-text-muted);
    margin-bottom: var(--space-2);
  }

  .head {
    display: grid;
    gap: var(--space-3);
    justify-items: start;
  }

  .head h1 {
    overflow-wrap: anywhere;
  }

  .meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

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

  .muted,
  .next {
    color: var(--color-text-muted);
  }

  .next {
    margin-top: var(--space-5);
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
</style>
