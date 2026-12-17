<script lang="ts" module>
  export interface Effect {
    label: string;
    value: string;
  }
</script>

<script lang="ts">
  import { tick, type Snippet } from 'svelte';
  import { ApiError, describeError, WriteReplyLost } from '../lib/api';
  import Alert from './Alert.svelte';

  /**
   * One reviewed journal operation. The person fills the fields, the dialog
   * shows exactly what will be recorded and where, and only then submits.
   * A retry after a failure sends the same request with the same
     * idempotency key for operations that support it.
   */
  let {
    open = $bindable(false),
    title,
    intro,
    fields,
    effects,
    problem = null,
    problemField = null,
    confirmLabel,
    waitingLabel = 'Recording…',
    terminal = null,
    onreview = null,
    assurance = null,
    blocked = null,
    blockedLink = null,
    submit,
    ondone,
    conflictRecovery,
  }: {
    open?: boolean;
    title: string;
    intro?: string;
    fields?: Snippet;
    /** The exact values that will be recorded, shown before confirming. */
    effects: Effect[];
    /** A validation message; while set, the operation cannot be confirmed. */
    problem?: string | null;
    /** The id of the field the message is about. The message is linked to it and the field is marked invalid. */
    problemField?: string | null;
    confirmLabel: string;
    waitingLabel?: string;
    /** Instructions when the console's terminal must confirm the write. */
    terminal?: string | null;
    /** Asked before the review opens (for example a preview from the console). Throwing keeps the form open. */
    onreview?: (() => Promise<void>) | null;
    /** Facts about the assurance level, shown in the review. */
    assurance?: Snippet | null;
    /** A reason the write cannot be confirmed; while set, confirming is disabled. */
    blocked?: string | null;
    /** Where the person can fix the reason, shown after it. */
    blockedLink?: { href: string; label: string } | null;
    submit: () => Promise<unknown>;
    ondone?: (result: unknown) => void;
    conflictRecovery?: { code: string; label: string; refresh: () => void };
  } = $props();

  const uid = `op-${Math.random().toString(36).slice(2, 10)}`;
  const problemId = `${uid}-problem`;
  let dialog: HTMLDialogElement | undefined = $state();
  let reviewing = $state(false);
  let busy = $state(false);
  let error = $state<string | null>(null);
  let conflict = $state(false);
  let stale = $state(false);
  let uncertain = $state(false);
  let confirmButton: HTMLButtonElement | undefined = $state();
  let refreshButton: HTMLButtonElement | undefined = $state();
  let previewing = $state(false);
  let prepError = $state<string | null>(null);

  // A message about one field is read with that field, and the field is marked invalid while it shows.
  $effect(() => {
    const field =
      problem && problemField && dialog && !reviewing ? dialog.querySelector<HTMLElement>(`[id="${problemField}"]`) : null;
    if (!field) return;
    field.setAttribute('aria-describedby', problemId);
    field.setAttribute('aria-invalid', 'true');
    return () => {
      if (field.getAttribute('aria-describedby') === problemId) field.removeAttribute('aria-describedby');
      field.removeAttribute('aria-invalid');
    };
  });

  $effect(() => {
    if (!dialog) return;
    if (open && !dialog.open) {
      reviewing = false;
      error = null;
      conflict = false;
      stale = false;
      uncertain = false;
      prepError = null;
      dialog.showModal();
      tick().then(() => dialog?.querySelector<HTMLElement>('input, textarea, select, button[data-variant="act"]')?.focus());
    } else if (!open && dialog.open) {
      dialog.close();
    }
  });

  async function review() {
    if (problem || previewing) return;
    prepError = null;
    if (onreview) {
      previewing = true;
      try {
        await onreview();
      } catch (failure) {
        prepError = describeError(failure);
        return;
      } finally {
        previewing = false;
      }
    }
    reviewing = true;
    await tick();
    dialog?.querySelector<HTMLElement>('.review-summary')?.focus();
  }

  async function confirm() {
    if (busy || blocked || stale) return;
    busy = true;
    error = null;
    try {
      const result = await submit();
      open = false;
      ondone?.(result);
    } catch (failure) {
      error = describeError(failure);
      conflict = failure instanceof ApiError && failure.status === 409;
      stale = conflict && failure instanceof ApiError && failure.code === conflictRecovery?.code;
      uncertain = failure instanceof WriteReplyLost ||
        (failure instanceof ApiError && (failure.status >= 500 || failure.code === 'invalid_response'));
    } finally {
      busy = false;
    }
    if (open && error) {
      await tick();
      if (document.activeElement === document.body || document.activeElement === dialog) {
        (stale ? refreshButton : confirmButton)?.focus();
      }
    }
  }
</script>

<dialog bind:this={dialog} class="operation" aria-labelledby="{uid}-title" onclose={() => (open = false)}>
  <form
    method="dialog"
    onsubmit={(event) => {
      event.preventDefault();
      if (reviewing) confirm();
      else review();
    }}
  >
    <h2 id="{uid}-title">{title}</h2>
    {#if intro}<p class="intro">{intro}</p>{/if}

    {#if !reviewing}
      <div class="fields">{@render fields?.()}</div>
      {#if problem}<p class="problem" id={problemId} role="status">{problem}</p>{/if}
      {#if prepError}<p class="problem" role="alert">{prepError}</p>{/if}
      <div class="actions">
        <button type="button" class="button" onclick={() => (open = false)}>Cancel</button>
        <button type="submit" class="button" data-variant="act" disabled={!!problem || previewing}>
          {previewing ? 'Checking…' : 'Review'}
        </button>
      </div>
    {:else}
      <section class="review-summary" tabindex="-1" aria-labelledby="{uid}-review">
        <h3 id="{uid}-review">What will be recorded</h3>
        <dl>
          {#each effects as effect (effect.label)}
            <dt>{effect.label}</dt>
            <dd>{effect.value || '—'}</dd>
          {/each}
        </dl>
        {#if assurance}{@render assurance()}{/if}
        {#if terminal}
          <p class="terminal"><strong>Terminal confirmation:</strong> {terminal}</p>
        {/if}
        {#if blocked}
          <p class="problem" role="status">
            {blocked}
            {#if blockedLink}<a href={blockedLink.href}>{blockedLink.label}</a>{/if}
          </p>
        {/if}
      </section>
      {#if error}
        <Alert urgent title={uncertain ? 'Could not confirm whether this was recorded' : 'Nothing was recorded'}>
          <p>{error}</p>
          <p>
            {stale
              ? 'The goal changed while you reviewed it. Refresh the goal before revising it again.'
              : conflict
              ? 'The journal changed since you opened this. Close it and review the current state.'
              : uncertain && !conflictRecovery
                ? 'Check the current state before trying again.'
                : 'Retry without editing to send the same request.'}
          </p>
        </Alert>
      {/if}
      <div class="actions">
        {#if stale && conflictRecovery}
          <button type="button" class="button" data-variant="act" bind:this={refreshButton} onclick={() => {
            open = false;
            conflictRecovery?.refresh();
          }}>{conflictRecovery.label}</button>
        {:else}
          <button type="button" class="button" onclick={() => (reviewing = false)} disabled={busy}>Edit</button>
          <button type="submit" class="button" data-variant="act" bind:this={confirmButton} disabled={busy || !!blocked}>
            {busy ? waitingLabel : confirmLabel}
          </button>
        {/if}
      </div>
    {/if}
  </form>
</dialog>

<style>
  .operation {
    width: min(38rem, calc(100vw - 2rem));
    max-height: calc(100vh - 2rem);
    padding: 0;
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    color: var(--color-text);
    box-shadow: var(--shadow-raised);
  }

  .operation::backdrop {
    background: var(--color-scrim);
  }

  form {
    display: grid;
    gap: var(--space-3);
    padding: var(--space-5);
  }

  .intro,
  .problem {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .fields {
    display: grid;
    gap: var(--space-2);
  }

  .fields :global(label) {
    margin-top: var(--space-2);
    font-size: var(--text-sm);
    font-weight: 600;
  }

  .fields :global(.hint) {
    font-weight: 400;
    color: var(--color-text-muted);
  }

  .fields :global(textarea) {
    font: inherit;
    color: var(--color-text);
    background: var(--color-surface);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-sm);
    padding: var(--space-2) var(--space-3);
    resize: vertical;
  }

  .review-summary {
    display: grid;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .review-summary:focus-visible {
    box-shadow: var(--focus-ring);
  }

  dl {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: var(--space-2) var(--space-4);
    margin: 0;
    font-size: var(--text-sm);
  }

  dt {
    color: var(--color-text-muted);
  }

  dd {
    margin: 0;
    min-width: 0;
    overflow-wrap: anywhere;
    white-space: pre-wrap;
  }

  .terminal {
    font-size: var(--text-sm);
    padding: var(--space-2) var(--space-3);
    border-left: 3px solid var(--color-act);
    background: var(--color-act-surface);
  }

  .actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--space-2);
  }

  button[disabled] {
    cursor: not-allowed;
    opacity: 0.6;
  }
</style>
