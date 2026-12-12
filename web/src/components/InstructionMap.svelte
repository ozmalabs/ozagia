<script lang="ts">
  import { postJson, randomId } from '../lib/api';
  import { loadGoal } from '../lib/goal.svelte';
  import {
    blockedText,
    blockingFindings,
    confirmLabel,
    instructionProblem,
    instructionStatus,
    shortDigest,
  } from '../lib/instruction';
  import type { Problem } from '../lib/research';
  import type { GoalPayload, InstructionConfirmResult } from '../lib/types';
  import Alert from './Alert.svelte';
  import Chip from './Chip.svelte';

  /**
   * The goal's instruction map: the rendering people read, its status and digest. A contributor
   * confirms a pending proposal here, or a map carried forward from an earlier revision, in one step.
   * Confirmation is fenced to the goal's current revision and is recorded with the digest, so the
   * confirmed text is the text that was shown. A map with a blocking check cannot be confirmed.
   */
  let { goal }: { goal: GoalPayload } = $props();

  const panel = $derived(goal.instruction);
  const shown = $derived(panel.shown);
  const findings = $derived(shown?.findings ?? []);
  const blocks = $derived(blockingFindings(findings));
  const warnings = $derived(findings.filter((item) => item.severity === 'warn'));
  let busy = $state(false);
  let notice = $state('');
  let problem = $state<Problem | null>(null);

  async function confirm() {
    if (!shown || busy || !panel.can_confirm) return;
    busy = true;
    problem = null;
    notice = '';
    try {
      const result = await postJson<InstructionConfirmResult>('/api/instruction/confirm', {
        project_id: goal.project_id,
        intent_id: goal.intent_id,
        digest: shown.digest,
        expected_revision_hash: panel.revision_hash,
        idempotency_key: randomId(),
      });
      await loadGoal(goal.project_id, goal.intent_id);
      notice = result.changed
        ? 'The instruction map is confirmed. Runs for this goal will send its requirements.'
        : 'This instruction map was already confirmed.';
    } catch (error) {
      problem = instructionProblem(error);
      // A refusal can mean this page is behind the journal, so read the goal again.
      await loadGoal(goal.project_id, goal.intent_id);
    } finally {
      busy = false;
    }
  }
</script>

<section class="instruction" aria-labelledby="instruction-heading">
  <div class="head">
    <h2 id="instruction-heading">Instruction map</h2>
    {#if shown}
      {#if shown.status === 'carried' || panel.carry?.recorded}
        <Chip label={shown.status === 'confirmed' ? 'Confirmed' : 'Carried forward'} tone={shown.status === 'confirmed' ? 'ok' : 'act'} />
      {:else}
        <Chip label={shown.status === 'confirmed' ? 'Confirmed' : 'Proposal'} tone={shown.status === 'confirmed' ? 'ok' : 'act'} />
      {/if}
    {/if}
  </div>

  {#if !shown}
    <p class="muted">No instruction map is recorded for this revision.</p>
  {:else}
    <p>{instructionStatus(panel)}</p>
    <p class="digest">
      Digest <code class="id" title={shown.digest}>{shortDigest(shown.digest)}</code>
      <span class="visually-hidden">full digest {shown.digest}</span>
    </p>

    {#if panel.carry}
      <div class="changes">
        <h3>What changed since revision {panel.carry.source_revision}</h3>
        <ul>
          {#each panel.carry.changes as change, index (index)}
            <li>{change}</li>
          {/each}
        </ul>
        <p class="muted">Check that the map below still fits this revision before you confirm it.</p>
      </div>
    {/if}

    {#if shown.error}
      <Alert urgent title="This map cannot be shown"><p>The stored copy of this map cannot be read ({shown.error}), so it cannot be confirmed or run.</p></Alert>
    {:else if shown.prose}
      <pre class="prose">{shown.prose}</pre>
    {/if}

    {#if shown.status !== 'confirmed' && shown.incomplete_acceptance.length}
      <p class="muted">
        Needs a check before it can be confirmed: {shown.incomplete_acceptance.join(', ')}.
      </p>
    {/if}

    {#if blocks.length}
      <Alert urgent title="Blocking checks">
        <p>{blockedText(findings)}</p>
        <ul class="findings">
          {#each blocks as item, index (index)}
            <li><code>{item.code}</code> {item.message}</li>
          {/each}
        </ul>
      </Alert>
    {/if}
    {#if warnings.length}
      <ul class="findings warn" aria-label="Warnings about this map">
        {#each warnings as item, index (index)}
          <li><code>{item.code}</code> {item.message}</li>
        {/each}
      </ul>
    {/if}

    {#if panel.can_confirm}
      <p>
        <button type="button" class="button" data-variant="act" disabled={busy} onclick={confirm}>{confirmLabel(panel)}</button>
      </p>
    {:else if shown.status !== 'confirmed' && !goal.writes}
      <p class="muted">Confirming a map needs the contributor role on this project.</p>
    {/if}
  {/if}

  <p class="notice" role="status" aria-live="polite">{notice}</p>
  {#if problem}
    <Alert urgent title={problem.title}><p>{problem.message}</p></Alert>
  {/if}
</section>

<style>
  .instruction {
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

  h3 {
    margin: 0 0 var(--space-2);
    font-size: var(--text-base);
  }

  p {
    margin: 0;
  }

  .muted {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .digest {
    font-size: var(--text-sm);
    color: var(--color-text-muted);
  }

  .id {
    overflow-wrap: anywhere;
  }

  .changes ul,
  .findings {
    margin: 0;
    padding-left: var(--space-4);
    font-size: var(--text-sm);
  }

  .findings.warn {
    color: var(--color-text-muted);
  }

  .prose {
    margin: 0;
    padding: var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    font-family: inherit;
    font-size: var(--text-sm);
  }
</style>
