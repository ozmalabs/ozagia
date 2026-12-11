<script lang="ts">
  import { describeError, getJson, postJson, randomId } from '../lib/api';
  import {
    countsLine,
    investigationTitle,
    linkedMessage,
    linkProblem,
    type Problem,
    unavailableReason,
    unlinkedFor,
  } from '../lib/research';
  import { loadResearch } from '../lib/research.svelte';
  import { href } from '../lib/routes';
  import type { GoalPayload, InvestigationListing, InvestigationSummary, ResearchLinkResult } from '../lib/types';
  import Alert from './Alert.svelte';
  import Chip from './Chip.svelte';
  import EmptyState from './EmptyState.svelte';

  /**
   * The investigations linked to one goal. Linking and unlinking are journal
   * operations on this goal, fenced to its current revision. Unlinking leaves
   * the investigation's file alone and can be undone by linking it again.
   */
  let {
    goal,
    onchanged,
  }: { goal: GoalPayload; onchanged: (message: string) => void | Promise<void> } = $props();

  const linkedIds = $derived(new Set(goal.investigations.map((item) => item.investigation_id)));
  let picker: HTMLDialogElement | undefined = $state();
  let pickerOpen = $state(false);
  let loading = $state(false);
  let candidates = $state<InvestigationSummary[]>([]);
  let chosen = $state<string | null>(null);
  let busy = $state(false);
  let problem = $state<Problem | null>(null);
  let confirming = $state<string | null>(null);

  $effect(() => {
    if (!picker) return;
    if (pickerOpen && !picker.open) {
      picker.showModal();
    } else if (!pickerOpen && picker.open) {
      picker.close();
    }
  });

  async function openPicker() {
    problem = null;
    chosen = null;
    pickerOpen = true;
    loading = true;
    try {
      const listing = await getJson<InvestigationListing>('/api/research/investigations', {
        project_id: goal.project_id,
      });
      const project = listing.projects.find((row) => row.project_id === goal.project_id);
      candidates = unlinkedFor(project?.investigations ?? [], linkedIds);
    } catch (error) {
      problem = { title: 'Investigations could not be listed', message: describeError(error) };
      candidates = [];
    } finally {
      loading = false;
    }
  }

  // One request at a time. `busy` stays set until the goal has been read again,
  // so a control that is still on screen cannot send a second request for the
  // same change while the page catches up with the journal. Every attempt
  // sends a fresh idempotency key: a retry after a lost reply is then judged
  // by the goal's links, not by a key that might belong to an earlier attempt.
  async function link() {
    if (!chosen || busy) return;
    busy = true;
    problem = null;
    try {
      const result = await postJson<ResearchLinkResult>('/api/research/link', {
        project_id: goal.project_id,
        intent_id: goal.intent_id,
        investigation_id: chosen,
        expected_revision_hash: goal.revision.revision_hash,
        idempotency_key: randomId(),
      });
      pickerOpen = false;
      await loadResearch(true);
      await onchanged(linkedMessage(result));
    } catch (error) {
      problem = linkProblem(error, 'link');
      // A refusal can mean this page is behind the journal, so read the goal again.
      await loadResearch(true);
      await onchanged('');
    } finally {
      busy = false;
    }
  }

  async function unlink(investigationId: string) {
    if (busy) return;
    busy = true;
    problem = null;
    try {
      const result = await postJson<ResearchLinkResult>('/api/research/unlink', {
        project_id: goal.project_id,
        intent_id: goal.intent_id,
        investigation_id: investigationId,
        expected_revision_hash: goal.revision.revision_hash,
        idempotency_key: randomId(),
      });
      confirming = null;
      await loadResearch(true);
      const stillLinked = result.superseded_by_concurrent && result.linked;
      await onchanged(
        stillLinked
          ? 'The investigation is still linked: another change was recorded at the same time.'
          : 'The investigation is no longer linked. Its file was not changed.',
      );
    } catch (error) {
      problem = linkProblem(error, 'unlink');
      confirming = null;
      await loadResearch(true);
      await onchanged('');
    } finally {
      busy = false;
    }
  }
</script>

<section class="links" aria-labelledby="linked-heading">
  <div class="head">
    <h2 id="linked-heading">Linked investigations</h2>
    {#if goal.writes}
      <button type="button" class="button" data-variant="act" onclick={openPicker}>Link investigation</button>
    {/if}
  </div>

  {#if problem && !pickerOpen}
    <Alert urgent title={problem.title}><p>{problem.message}</p></Alert>
  {/if}

  {#if goal.investigations.length === 0}
    <EmptyState title="No investigation is linked to this goal">
      <p>
        {goal.writes
          ? 'Link an investigation from this project to read its sources, claims and evidence here.'
          : goal.console_writes
            ? 'You need the contributor role to link investigations.'
            : 'This console is read-only. Links are made from a signed-in session with the contributor role.'}
      </p>
    </EmptyState>
  {:else}
    <ul class="linked">
      {#each goal.investigations as item (item.investigation_id)}
        <li>
          <div class="row">
            <a class="name" href={href.goalInvestigate(goal.project_id, goal.intent_id, item.investigation_id, 'library')}>
              {item.question?.trim() || item.investigation_id}
            </a>
            <span class="id">{item.investigation_id}</span>
            {#if !item.available}
              <Chip label="Unavailable" tone="danger" />
            {/if}
          </div>
          {#if item.available && item.counts}
            <p class="muted num">{countsLine(item.counts)}</p>
          {:else if !item.available}
            <p class="muted">Cannot be read: {unavailableReason(item.reason)}. The link can still be removed.</p>
          {/if}
          {#if goal.writes}
            {#if confirming === item.investigation_id}
              <p class="confirm">
                <span>Unlink “{investigationTitle(item)}” from this goal? You can link it again.</span>
                <button type="button" class="button" data-variant="act" disabled={busy} onclick={() => unlink(item.investigation_id)}>
                  Confirm unlink
                </button>
                <button type="button" class="button" data-variant="quiet" onclick={() => (confirming = null)}>Keep link</button>
              </p>
            {:else}
              <button type="button" class="button" data-variant="quiet" onclick={() => (confirming = item.investigation_id)}>
                Unlink<span class="visually-hidden"> {investigationTitle(item)}</span>
              </button>
            {/if}
          {/if}
        </li>
      {/each}
    </ul>
  {/if}
</section>

<dialog
  bind:this={picker}
  class="picker"
  aria-labelledby="picker-title"
  onclose={() => (pickerOpen = false)}
>
  <form method="dialog" onsubmit={(event) => { event.preventDefault(); link(); }}>
    <h2 id="picker-title">Link an investigation</h2>
    <p class="muted">
      The link is recorded in this goal's journal. The investigation's file does not change.
    </p>
    {#if loading}
      <p class="muted" aria-busy="true">Reading this project's investigations…</p>
    {:else if candidates.length === 0}
      <p class="muted">Every investigation in this project is already linked to this goal, or none are recorded.</p>
    {:else}
      <fieldset>
        <legend class="visually-hidden">Investigations in {goal.project_name}</legend>
        {#each candidates as item (item.investigation_id)}
          <label class="choice">
            <input type="radio" name="investigation" value={item.investigation_id} bind:group={chosen} />
            <span>
              <span class="name">{investigationTitle(item)}</span>
              <span class="id">{item.investigation_id}</span>
              {#if item.counts}<span class="muted">{countsLine(item.counts)}</span>{/if}
            </span>
          </label>
        {/each}
      </fieldset>
    {/if}
    {#if problem && pickerOpen}
      <Alert urgent title={problem.title}><p>{problem.message}</p></Alert>
    {/if}
    <p class="actions">
      <button type="button" class="button" data-variant="quiet" onclick={() => (pickerOpen = false)}>Cancel</button>
      <button type="submit" class="button" data-variant="act" disabled={!chosen || busy}>Link to goal</button>
    </p>
  </form>
</dialog>

<style>
  .links {
    display: grid;
    gap: var(--space-3);
    margin-top: var(--space-4);
  }

  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  .linked {
    margin: 0;
    padding: 0;
    list-style: none;
    display: grid;
    gap: var(--space-3);
  }

  .linked li {
    display: grid;
    gap: var(--space-1);
    padding-bottom: var(--space-3);
    border-bottom: 1px solid var(--color-border);
  }

  .row {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: var(--space-2) var(--space-3);
  }

  .name {
    font-weight: 600;
    color: var(--color-text);
    overflow-wrap: anywhere;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
    margin: 0;
  }

  .confirm {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
    margin: 0;
  }

  .picker {
    width: min(36rem, 92vw);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    color: var(--color-text);
    padding: var(--space-4);
  }

  .picker form {
    display: grid;
    gap: var(--space-3);
  }

  .picker h2 {
    font-size: var(--text-lg);
  }

  fieldset {
    border: none;
    margin: 0;
    padding: 0;
    display: grid;
    gap: var(--space-2);
    max-height: 50vh;
    overflow-y: auto;
  }

  .choice {
    display: flex;
    gap: var(--space-2);
    align-items: flex-start;
    padding: var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
  }

  .choice > span {
    display: grid;
    gap: 2px;
  }

  .actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--space-2);
    margin: 0;
  }
</style>
