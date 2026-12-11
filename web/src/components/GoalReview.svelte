<script lang="ts">
  import { tick } from 'svelte';
  import { describeError, postJson, randomId } from '../lib/api';
  import type { SiteProject } from '../lib/types';
  import Alert from './Alert.svelte';

  let {
    open = $bindable(false),
    outcome = $bindable(''),
    projects,
    defaultProject,
    onsaved,
  }: {
    open?: boolean;
    outcome?: string;
    projects: readonly SiteProject[];
    defaultProject: string | null;
    onsaved: (projectId: string, intentId: string) => void;
  } = $props();

  let dialog: HTMLDialogElement | undefined = $state();
  let projectId = $state('');
  let criteriaText = $state('');
  let saving = $state(false);
  let error = $state<string | null>(null);
  // One request identity per review, so a retry after a lost response is
  // recognised as the same write instead of a second goal.
  let request = $state({ intent: '', submit: '', link: '' });

  const project = $derived(projects.find((p) => p.id === projectId));
  const criteria = $derived(
    criteriaText
      .split('\n')
      .map((line) => line.trim())
      .filter(Boolean),
  );
  const duplicate = $derived(new Set(criteria).size !== criteria.length);
  /** The first problem with the form, and the field it is about. */
  const check = $derived<{ message: string; field: string } | null>(
    !outcome.trim()
      ? { message: 'Describe the outcome you want.', field: 'goal-outcome' }
      : outcome.length > 4000
        ? { message: 'Keep the outcome under 4,000 characters.', field: 'goal-outcome' }
        : criteria.length > 32
          ? { message: 'Use at most 32 success criteria.', field: 'goal-criteria' }
          : criteria.some((c) => c.length > 300)
            ? { message: 'Keep each success criterion under 300 characters.', field: 'goal-criteria' }
            : duplicate
              ? { message: 'Each success criterion must be different.', field: 'goal-criteria' }
              : !project
                ? { message: 'Choose a project.', field: 'goal-project' }
                : null,
  );
  const problem = $derived(check?.message ?? null);
  const problemField = $derived(check?.field ?? null);
  const problemId = 'goal-review-problem';

  // The message is read with the field it describes, and that field is marked invalid while it shows.
  $effect(() => {
    const field =
      problem && problemField && dialog ? dialog.querySelector<HTMLElement>(`[id="${problemField}"]`) : null;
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
      projectId = projects.some((p) => p.id === defaultProject) ? (defaultProject as string) : (projects[0]?.id ?? '');
      criteriaText = '';
      error = null;
      const id = randomId();
      request = { intent: `site-intent-${id}`, submit: `site-submit-${id}`, link: `site-link-${id}` };
      dialog.showModal();
      tick().then(() => dialog?.querySelector<HTMLElement>('#goal-outcome')?.focus());
    } else if (!open && dialog.open) {
      dialog.close();
    }
  });

  async function save() {
    if (problem || saving || !project) return;
    saving = true;
    error = null;
    try {
      const result = await postJson<{ intent_id: string }>('/api/intent/create', {
        project_id: project.id,
        intent_id: request.intent,
        requested_outcome: outcome.trim(),
        criteria,
        submit_key: request.submit,
        link_key: request.link,
      });
      open = false;
      onsaved(project.id, result.intent_id);
    } catch (failure) {
      error = describeError(failure);
    } finally {
      saving = false;
    }
  }
</script>

<dialog bind:this={dialog} class="review" aria-labelledby="goal-review-title" onclose={() => (open = false)}>
  <form
    method="dialog"
    onsubmit={(event) => {
      event.preventDefault();
      save();
    }}
  >
    <h2 id="goal-review-title">Save as a goal</h2>

    <label for="goal-outcome">Outcome</label>
    <textarea id="goal-outcome" bind:value={outcome} rows="3" maxlength="4000"></textarea>

    <label for="goal-criteria">Success criteria <span class="optional">one per line, optional</span></label>
    <textarea id="goal-criteria" bind:value={criteriaText} rows="3" placeholder="How will you know it is done?"></textarea>

    <label for="goal-project">Project</label>
    <select id="goal-project" bind:value={projectId}>
      {#each projects as option (option.id)}
        <option value={option.id}>{option.name}</option>
      {/each}
    </select>

    <section class="effect" aria-labelledby="goal-effect-title">
      <h3 id="goal-effect-title">What will change</h3>
      {#if project}
        <p>
          Two records are added to the outcomes journal of <strong>{project.name}</strong>: the goal, and its link to
          the project.
          {#if project.journal === 'absent'}This creates that project's journal.{/if}
          No repository files change and no agent starts.
        </p>
        <p class="undo">
          The journal is append-only: a saved goal stays in its history. Cancelling goals from the site comes with goal
          operations in a later phase.
        </p>
      {/if}
    </section>

    {#if error}
      <Alert urgent title="The goal was not saved">
        <p>{error}</p>
        <p>Saving again sends the same request, so it cannot create a second goal.</p>
      </Alert>
    {/if}
    {#if problem}<p class="problem" id={problemId} role="status">{problem}</p>{/if}

    <div class="actions">
      <button type="button" class="button" onclick={() => (open = false)}>Keep editing</button>
      <button type="submit" class="button" data-variant="act" disabled={!!problem || saving} aria-disabled={!!problem || saving}>
        {saving ? 'Saving…' : 'Save goal'}
      </button>
    </div>
  </form>
</dialog>

<style>
  .review {
    width: min(36rem, calc(100vw - 2rem));
    padding: 0;
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    color: var(--color-text);
    box-shadow: var(--shadow-raised);
  }

  .review::backdrop {
    background: var(--color-scrim);
  }

  form {
    display: grid;
    gap: var(--space-2);
    padding: var(--space-5);
  }

  h2 {
    margin-bottom: var(--space-2);
  }

  label {
    margin-top: var(--space-2);
    font-size: var(--text-sm);
    font-weight: 600;
  }

  .optional {
    font-weight: 400;
    color: var(--color-text-muted);
  }

  textarea {
    font: inherit;
    color: var(--color-text);
    background: var(--color-surface);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-sm);
    padding: var(--space-2) var(--space-3);
    resize: vertical;
  }

  .effect {
    margin-top: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    display: grid;
    gap: var(--space-2);
    font-size: var(--text-sm);
  }

  .undo,
  .problem {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .actions {
    display: flex;
    justify-content: flex-end;
    gap: var(--space-2);
    margin-top: var(--space-3);
  }

  button[disabled] {
    cursor: not-allowed;
    opacity: 0.6;
  }
</style>
