<script lang="ts">
  import { tick, untrack } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import GoalHistory from '../components/GoalHistory.svelte';
  import GoalInvestigate from '../components/GoalInvestigate.svelte';
  import GoalOverview from '../components/GoalOverview.svelte';
  import GoalPlan from '../components/GoalPlan.svelte';
  import Inspector from '../components/Inspector.svelte';
  import AddWork from '../components/ops/AddWork.svelte';
  import EvidenceAndGates, { type GateMode } from '../components/ops/EvidenceAndGates.svelte';
  import ReviseGoal from '../components/ops/ReviseGoal.svelte';
  import WorkAction, { type WorkMode } from '../components/ops/WorkAction.svelte';
  import { parkedFor } from '../lib/assurance';
  import { absoluteTime, relativeTime, stateLabel } from '../lib/format';
  import { goalEntry, loadGoal } from '../lib/goal.svelte';
  import { loadInbox } from '../lib/inbox.svelte';
  import { rememberProject } from '../lib/place';
  import { href, type InvestigationView, type Lens } from '../lib/routes';
  import { restorePlace } from '../lib/router.svelte';
  import { loadProject } from '../lib/site.svelte';
  import type { GoalWork } from '../lib/types';

  let {
    projectId,
    intentId,
    lens,
    investigationId,
    view,
  }: {
    projectId: string;
    intentId: string;
    lens: Lens;
    investigationId?: string;
    view?: InvestigationView;
  } = $props();

  let inspectorOpen = $state(false);
  let reviseOpen = $state(false);
  let addOpen = $state(false);
  let gateOpen = $state(false);
  let gateMode = $state<GateMode>('evidence');
  let workOpen = $state(false);
  let workMode = $state<WorkMode>('start');
  let workItem = $state<GoalWork | null>(null);
  let notice = $state('');
  let actionsMenu: HTMLDetailsElement | undefined = $state();
  let actionsSummary: HTMLElement | undefined = $state();
  /** True while a dialog chosen from Goal actions is open. */
  let fromActions = false;

  /**
   * Goal actions closes its menu when an item is chosen, so the item that opened the dialog is hidden
   * when the dialog closes. Focus goes back to the Goal actions summary instead.
   */
  function chooseAction(open: () => void) {
    if (actionsMenu) actionsMenu.open = false;
    fromActions = true;
    open();
  }

  $effect(() => {
    if (!reviseOpen && !addOpen && !gateOpen && fromActions) {
      fromActions = false;
      tick().then(() => actionsSummary?.focus());
    }
  });

  const entry = $derived(goalEntry(projectId, intentId));
  const goal = $derived(entry?.status === 'ready' ? entry.data : null);
  const active = $derived(!!goal && ['accepted', 'running', 'waiting_decision'].includes(goal.status));
  const canWrite = $derived(!!goal && goal.writes && active);
  // One heading element across loading, error and ready states, so focus
  // moved to it on navigation is not lost when the data arrives.
  const heading = $derived(
    goal ? goal.revision.requested_outcome : entry?.status === 'error' && entry.code === 'goal_not_found' ? 'Goal not found' : 'Goal',
  );

  $effect(() => {
    const p = projectId;
    const i = intentId;
    untrack(() => {
      rememberProject(p);
      loadGoal(p, i).then(restorePlace);
    });
  });

  function openGate(mode: GateMode) {
    gateMode = mode;
    gateOpen = true;
  }

  // A decision or evidence record parked for a sign-in resumes here: reopen
  // its dialog once per gate or goal.
  let resumed = '';
  $effect(() => {
    const current = goal;
    if (!current) return;
    const pending = current.pending_decision;
    const goalScope = `${current.project_id}/${current.intent_id}`;
    const scope = pending ? `${goalScope}/${pending.gate_id}` : goalScope;
    untrack(() => {
      if (resumed === scope) return;
      resumed = scope;
      if (pending && parkedFor('decision', scope)) openGate('decision');
      else if (parkedFor('evidence', goalScope)) openGate('evidence');
    });
  });

  function act(work: GoalWork, mode: WorkMode) {
    workItem = work;
    workMode = mode;
    workOpen = true;
  }

  // After any write: re-read the goal, its project and the inbox, and say
  // what happened without moving focus.
  async function refresh(message: string) {
    notice = message;
    await Promise.all([loadGoal(projectId, intentId), loadProject(projectId, true), loadInbox()]);
  }

  const LENSES: { id: Lens; label: string }[] = [
    { id: 'overview', label: 'Overview' },
    { id: 'plan', label: 'Plan' },
    { id: 'history', label: 'History' },
    { id: 'investigate', label: 'Investigate' },
  ];
</script>

<p class="crumb"><a href={href.project(projectId)}>{goal?.project_name ?? projectId}</a></p>
<h1 tabindex="-1" class="title">{heading}</h1>

{#if !entry || entry.status === 'loading'}
  <p class="muted" aria-busy="true">Reading the project's journal…</p>
{:else if entry.status === 'error'}
  {#if entry.code === 'goal_not_found'}
    <EmptyState title="This project has no goal with this ID">
      <p>It may belong to another project, or the link may be mistyped.</p>
      {#snippet action()}<a class="button" href={href.project(projectId)}>Back to the project</a>{/snippet}
    </EmptyState>
  {:else}
    <Alert urgent title="This goal could not be read"><p>{entry.message}</p></Alert>
  {/if}
{:else if goal}
  {@const state = stateLabel(goal.status)}
  <header class="head">
    <p class="meta">
      <Chip label={state.label} tone={state.tone} />
      {#if goal.pending_decision}<Chip label="Decision needed" tone="act" />{/if}
      {#if !goal.linked}<Chip label="Not linked to this project" />{/if}
      <span>Revision {goal.revision.revision}</span>
      {#if goal.last_event}
        <span>
          Updated <time datetime={new Date(goal.last_event.timestamp).toISOString()} title={absoluteTime(goal.last_event.timestamp)}
            >{relativeTime(goal.last_event.timestamp)}</time
          >
        </span>
      {/if}
      {#if goal.criteria_summary.total}
        <span class="num">{goal.criteria_summary.satisfied} of {goal.criteria_summary.total} criteria met</span>
      {/if}
    </p>
    <div class="tools">
      {#if goal.writes && !goal.linked && active}
        <button type="button" class="button" data-variant="act" onclick={() => openGate('link')}>Link to {goal.project_name}</button>
      {/if}
      {#if canWrite && goal.linked}
        <details class="more" bind:this={actionsMenu}>
          <summary class="button" bind:this={actionsSummary}>Goal actions</summary>
          <div class="menu">
            <button type="button" class="button" data-variant="quiet" onclick={() => chooseAction(() => (reviseOpen = true))}>Revise goal</button>
            <button type="button" class="button" data-variant="quiet" onclick={() => chooseAction(() => (addOpen = true))}>Add work</button>
            <button type="button" class="button" data-variant="quiet" onclick={() => chooseAction(() => openGate('evidence'))}>Record evidence</button>
            <button type="button" class="button" data-variant="quiet" onclick={() => chooseAction(() => openGate('approval'))}>Request approval</button>
          </div>
        </details>
      {/if}
      <button type="button" class="button" data-variant="quiet" onclick={() => (inspectorOpen = true)}>Provenance</button>
    </div>
  </header>

  <p class="visually-hidden" role="status" aria-live="polite">{notice}</p>
  {#if notice}<p class="notice">{notice}</p>{/if}

  <nav class="lenses" aria-label="Goal views">
    {#each LENSES as item (item.id)}
      <a href={href.goal(projectId, intentId, item.id)} aria-current={lens === item.id ? 'page' : undefined}>{item.label}</a>
    {/each}
  </nav>

  {#if lens === 'plan'}
    <GoalPlan {goal} {act} onadd={() => (addOpen = true)} />
  {:else if lens === 'history'}
    <GoalHistory {projectId} {intentId} />
  {:else if lens === 'investigate'}
    <GoalInvestigate {goal} {investigationId} {view} onchanged={refresh} />
  {:else}
    <GoalOverview {goal} ondecide={() => openGate('decision')} />
  {/if}

  {#if !goal.writes}
    <p class="muted readonly">This console is read-only. Changes are made from a local workspace.</p>
  {/if}

  <ReviseGoal
    bind:open={reviseOpen}
    {goal}
    ondone={() => refresh('The revision was recorded.')}
    onstale={() => refresh('This draft was not recorded. Review the current goal before revising it again.')}
  />
  <AddWork bind:open={addOpen} {goal} ondone={() => refresh('The work was added.')} />
  <EvidenceAndGates
    bind:open={gateOpen}
    mode={gateMode}
    {goal}
    gate={goal.pending_decision}
    ondone={() => refresh(gateMode === 'link' ? 'The goal is linked to this project.' : 'Recorded in the journal.')}
  />
  {#if workItem}
    <WorkAction bind:open={workOpen} mode={workMode} {goal} work={workItem} ondone={() => refresh('Recorded in the journal.')} />
  {/if}

  <Inspector bind:open={inspectorOpen} title="Provenance">
    <dl class="facts">
      <dt>Goal ID</dt>
      <dd><span class="id">{goal.intent_id}</span></dd>
      <dt>Revision</dt>
      <dd class="num">{goal.revision.revision}</dd>
      <dt>Revision hash</dt>
      <dd><span class="id" title={goal.revision.revision_hash}>{goal.revision.revision_hash}</span></dd>
      <dt>Revision record</dt>
      <dd><span class="id">{goal.revision.record_id}</span></dd>
      {#if goal.last_event}
        <dt>Last event</dt>
        <dd><code>{goal.last_event.event}</code> at seq <span class="num">{goal.last_event.seq}</span></dd>
      {/if}
      <dt>Project links</dt>
      <dd>{goal.project_link_ids.join(', ') || 'none'}</dd>
      <dt>Journal cursor</dt>
      <dd class="num">{goal.cursor}</dd>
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
  }

  .title {
    overflow-wrap: anywhere;
    margin-bottom: var(--space-3);
  }

  .meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: var(--space-2) var(--space-3);
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .tools {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
  }

  .lenses {
    margin-top: var(--space-5);
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
    border-bottom: 1px solid var(--color-border);
  }

  .lenses a {
    padding: var(--space-2) var(--space-3);
    color: var(--color-text-muted);
    text-decoration: none;
    border-bottom: 2px solid transparent;
    margin-bottom: -1px;
  }

  .lenses a:hover {
    color: var(--color-text);
  }

  .lenses a[aria-current='page'] {
    color: var(--color-text);
    border-bottom-color: var(--color-text);
    font-weight: 600;
  }

  .notice {
    margin-top: var(--space-3);
    font-size: var(--text-sm);
    color: var(--color-text);
  }

  .muted {
    color: var(--color-text-muted);
  }

  .readonly {
    margin-top: var(--space-5);
    font-size: var(--text-sm);
  }

  .more {
    position: relative;
  }

  .more summary {
    list-style: none;
  }

  .more summary::-webkit-details-marker {
    display: none;
  }

  .menu {
    position: absolute;
    left: 0;
    top: calc(100% + var(--space-1));
    z-index: 4;
    display: grid;
    min-width: 13rem;
    padding: var(--space-1);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    box-shadow: var(--shadow-raised);
  }

  .menu .button {
    justify-content: flex-start;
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
