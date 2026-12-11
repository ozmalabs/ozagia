<script lang="ts" module>
  export interface RegistryRow {
    project_id: string;
    name: string;
    root: string;
    state: 'active' | 'archived' | string;
    state_dir: string | null;
  }
  export type AdminMode = 'add' | 'update' | 'archive' | 'restore';
</script>

<script lang="ts">
  import { postJson } from '../../lib/api';
  import OperationDialog from '../OperationDialog.svelte';

  /**
   * Project metadata in the owner registry. This changes which repositories
   * the site reads; it never writes workflow history or repository files.
   */
  let {
    open = $bindable(false),
    mode,
    row = null,
    ondone,
  }: { open?: boolean; mode: AdminMode; row?: RegistryRow | null; ondone: () => void } = $props();

  const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
  let projectId = $state('');
  let name = $state('');
  let repository = $state('');
  let stateDir = $state('');
  let useDefault = $state(false);

  $effect(() => {
    if (open) {
      projectId = row?.project_id ?? '';
      name = row?.name ?? '';
      repository = row?.root ?? '';
      stateDir = row?.state_dir ?? '';
      useDefault = false;
    }
  });

  const moved = $derived(mode === 'update' && row !== null && repository.trim() !== row.root);
  const spec = $derived.by(() => {
    const where = { label: 'Registry', value: 'owner project registry' };
    if (mode === 'archive' || mode === 'restore') {
      return {
        title: mode === 'archive' ? `Archive ${row?.name}` : `Restore ${row?.name}`,
        intro:
          mode === 'archive'
            ? 'Archived projects leave the site and the inbox. Their journals and repository are untouched, and you can restore them.'
            : 'Restores the project to the site and the inbox.',
        confirm: mode === 'archive' ? 'Archive project' : 'Restore project',
        effects: [where, { label: 'Project', value: `${row?.name} (${row?.project_id})` }],
        problem: null,
        body: { action: mode, project_id: row?.project_id },
      };
    }
    const effects = [
      where,
      { label: 'Project ID', value: projectId.trim() },
      { label: 'Name', value: name.trim() },
      { label: 'Repository', value: repository.trim() },
      { label: 'Outcomes state', value: useDefault ? "the repository's default" : stateDir.trim() || 'repository default' },
    ];
    const problem = !ID_RE.test(projectId.trim())
      ? 'Use letters, digits and _ . : - for the project ID.'
      : !name.trim()
        ? 'Name the project.'
        : !repository.trim()
          ? 'Give the repository path.'
          : moved && !stateDir.trim() && !useDefault
            ? 'The repository moved: give its outcomes state directory or choose the new repository default.'
            : null;
    const problemField = !ID_RE.test(projectId.trim())
      ? 'proj-id'
      : !name.trim()
        ? 'proj-name'
        : !repository.trim()
          ? 'proj-repo'
          : moved && !stateDir.trim() && !useDefault
            ? 'proj-state'
            : null;
    return mode === 'add'
      ? {
          title: 'Add a project',
          intro: 'Registers a repository so the site can read its outcomes journal. Nothing is created until its first goal.',
          confirm: 'Add project',
          effects,
          problem,
          problemField,
          body: { action: 'add', project_id: projectId.trim(), name: name.trim(), repository: repository.trim(), state_dir: stateDir.trim() || null },
        }
      : {
          title: `Edit ${row?.name}`,
          intro: 'Changes the project metadata. Moving the repository needs an explicit choice of outcomes journal.',
          confirm: 'Save changes',
          effects,
          problem,
          problemField,
          body: {
            action: 'update',
            project_id: projectId.trim(),
            name: name.trim(),
            repository: repository.trim(),
            state_dir: useDefault ? null : stateDir.trim() || null,
            use_default_state_dir: useDefault,
          },
        };
  });
</script>

<OperationDialog
  bind:open
  title={spec.title}
  intro={spec.intro}
  problem={spec.problem}
  problemField={spec.problemField}
  confirmLabel={spec.confirm}
  effects={spec.effects}
  submit={() => postJson('/api/project-registry', spec.body)}
  {ondone}
>
  {#snippet fields()}
    {#if mode === 'add' || mode === 'update'}
      <label for="proj-id">Project ID</label>
      <input id="proj-id" bind:value={projectId} maxlength="128" readonly={mode === 'update'} />
      <label for="proj-name">Name</label>
      <input id="proj-name" bind:value={name} maxlength="200" />
      <label for="proj-repo">Repository path</label>
      <input id="proj-repo" bind:value={repository} />
      <label for="proj-state">Outcomes state directory <span class="hint">optional; relative paths are inside the repository</span></label>
      <input id="proj-state" bind:value={stateDir} disabled={useDefault} />
      {#if mode === 'update'}
        <label class="check"><input type="checkbox" bind:checked={useDefault} /> Use the repository's default outcomes directory</label>
      {/if}
    {:else}
      <p class="hint">Review on the next step.</p>
    {/if}
  {/snippet}
</OperationDialog>

<style>
  .check {
    display: flex;
    gap: var(--space-2);
    align-items: center;
    font-weight: 400;
  }

  .check input {
    min-height: auto;
  }
</style>
