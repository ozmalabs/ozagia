<script lang="ts">
  import { postJson } from '../../lib/api';
  import { requestKey } from '../../lib/ops';
  import type { GoalPayload } from '../../lib/types';
  import OperationDialog from '../OperationDialog.svelte';

  let { open = $bindable(false), goal, ondone }: { open?: boolean; goal: GoalPayload; ondone: () => void } = $props();

  const KINDS = ['task', 'research', 'milestone', 'review', 'testing', 'planning'];
  let title = $state('');
  let description = $state('');
  let kind = $state('task');
  let depends = $state<string[]>([]);
  let key = $state('');

  const candidates = $derived(goal.work.filter((w) => w.revision_current));
  const link = $derived(goal.project_link_ids[0] ?? null);

  $effect(() => {
    if (open) {
      title = '';
      description = '';
      kind = 'task';
      depends = [];
      key = requestKey('work');
    }
  });

  const problem = $derived(
    !link
      ? 'Link this goal to the project before planning work.'
      : !title.trim()
        ? 'Name the work.'
        : title.length > 256
          ? 'Keep the title under 256 characters.'
          : description.length > 4000
            ? 'Keep the description under 4,000 characters.'
            : null,
  );
  const names = $derived(Object.fromEntries(candidates.map((w) => [w.work_id, w.title])));
</script>

<OperationDialog
  bind:open
  title="Add work"
  intro="Adds queued work to the goal's current revision. Nothing starts until someone starts or assigns it."
  {problem}
  problemField={link && !title.trim() ? 'work-title' : null}
  confirmLabel="Add work"
  effects={[
    { label: 'Journal', value: `${goal.project_name} outcomes journal` },
    { label: 'Goal revision', value: String(goal.revision.revision) },
    { label: 'Title', value: title.trim() },
    { label: 'Kind', value: kind },
    { label: 'Scope', value: description.trim() || 'none' },
    { label: 'Waits for', value: depends.map((id) => names[id] ?? id).join('\n') || 'nothing' },
  ]}
  submit={() =>
    postJson('/api/work/add', {
      project_id: goal.project_id,
      intent_id: goal.intent_id,
      project_link_id: link,
      title: title.trim(),
      description: description.trim(),
      kind,
      revision_hash: goal.revision.revision_hash,
      depends_on: depends,
      idempotency_key: key,
    })}
  {ondone}
>
  {#snippet fields()}
    <label for="work-title">Title</label>
    <input id="work-title" bind:value={title} maxlength="256" />
    <label for="work-description">Scope and expected delivery <span class="hint">optional</span></label>
    <textarea id="work-description" rows="3" bind:value={description} maxlength="4000"></textarea>
    <label for="work-kind">Kind</label>
    <select id="work-kind" bind:value={kind}>
      {#each KINDS as value (value)}<option {value}>{value}</option>{/each}
    </select>
    {#if candidates.length}
      <fieldset>
        <legend>Waits for <span class="hint">optional</span></legend>
        {#each candidates as item (item.work_id)}
          <label class="check">
            <input type="checkbox" value={item.work_id} bind:group={depends} />
            {item.title} <span class="hint">({item.state})</span>
          </label>
        {/each}
      </fieldset>
    {/if}
  {/snippet}
</OperationDialog>

<style>
  fieldset {
    margin-top: var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    padding: var(--space-2) var(--space-3);
    display: grid;
    gap: var(--space-1);
    max-height: 12rem;
    overflow: auto;
  }

  legend {
    font-size: var(--text-sm);
    font-weight: 600;
  }

  .check {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    font-weight: 400;
    margin: 0;
  }

  .check input {
    min-height: auto;
  }
</style>
