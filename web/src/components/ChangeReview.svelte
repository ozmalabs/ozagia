<script lang="ts">
  import Alert from './Alert.svelte';
  import Row from './Row.svelte';
  import { describeError, getJson } from '../lib/api';
  import { href } from '../lib/routes';

  type Worktrees = {
    findings: { level: string; message: string; path?: string; worktree?: string }[];
    worktrees: { path: string; branch: string; operation?: string; error?: string;
      base?: { ahead?: number; behind?: number }; dirty?: Record<string, number> }[];
  };
  type Plan = {
    changed_files: string[];
    selected_tests: { file: string; node_ids?: string[]; sources?: string[] }[];
    omitted: { file?: string; path?: string; id?: string; reason: string }[];
    not_assessed: string[];
    refused: boolean;
    fallback_used: boolean;
  };

  let worktreeBase = $state('main');
  let testBase = $state('HEAD');
  let head = $state('');
  let task = $state('');
  let worktrees = $state<Worktrees | null>(null);
  let plan = $state<Plan | null>(null);
  let worktreeError = $state('');
  let planError = $state('');
  let checking = $state(false);
  let planning = $state(false);

  async function checkWorktrees() {
    checking = true;
    worktrees = null;
    worktreeError = '';
    try {
      worktrees = await getJson<Worktrees>('/api/worktree', { base: worktreeBase.trim() });
    } catch (failure) {
      worktreeError = describeError(failure);
    } finally {
      checking = false;
    }
  }

  async function planTests() {
    planning = true;
    plan = null;
    planError = '';
    try {
      plan = await getJson<Plan>('/api/testing/plan', { base: testBase.trim(), head: head.trim(), task: task.trim() });
    } catch (failure) {
      planError = describeError(failure);
    } finally {
      planning = false;
    }
  }
</script>

<section aria-labelledby="change-title">
  <h2 id="change-title">Review a change</h2>
  <p>Check the Git worktrees before choosing which tests to run.</p>
  <p><a href={href.graph()}>Explore code relationships</a> to trace what depends on the changed code.</p>
  <details>
    <summary>Check worktree state</summary>
    <form onsubmit={(event) => { event.preventDefault(); checkWorktrees(); }}>
      <label>Compare with branch or revision <input bind:value={worktreeBase} required /></label>
      <button class="button" disabled={checking}>Check worktrees</button>
    </form>
    {#if checking}<p role="status">Checking worktrees…</p>{/if}
    {#if worktreeError}<Alert urgent title="Could not check worktrees"><p>{worktreeError}</p></Alert>{/if}
    {#if worktrees}
      <p role="status">{worktrees.worktrees.length} worktrees · {worktrees.findings.length} findings</p>
      {#if worktrees.findings.length}
        <ul>
          {#each worktrees.findings as finding}
            <Row title={finding.message} level="aware">
              {#snippet meta()}{finding.level} · {finding.path || finding.worktree || 'Workspace'}{/snippet}
            </Row>
          {/each}
        </ul>
      {/if}
      <ul>
        {#each worktrees.worktrees as tree}
          <Row title={tree.branch || 'Detached HEAD'}>
            {#snippet meta()}{tree.path} · {tree.base?.ahead ?? '—'} ahead · {tree.base?.behind ?? '—'} behind
              {#if tree.operation} · {tree.operation}{/if}
              {#if tree.error} · {tree.error}{/if}
              {#each Object.entries(tree.dirty ?? {}) as [name, count]} · {count} {name}{/each}
            {/snippet}
          </Row>
        {/each}
      </ul>
    {/if}
  </details>
  <details>
    <summary>Preview test selection</summary>
    <p>This builds a plan. It does not run tests or assess coverage.</p>
    <form onsubmit={(event) => { event.preventDefault(); planTests(); }}>
      <label>Base revision <input bind:value={testBase} required /></label>
      <label>Head revision <input bind:value={head} placeholder="Working tree" /></label>
      <label>Task class (optional) <input bind:value={task} placeholder="e.g. code_review" /></label>
      <button class="button" disabled={planning}>Preview tests</button>
    </form>
    {#if planning}<p role="status">Planning test selection…</p>{/if}
    {#if planError}<Alert urgent title="Could not plan tests"><p>{planError}</p></Alert>{/if}
    {#if plan}
      <p role="status">{plan.refused ? 'Plan refused.' : `${plan.selected_tests.length} test files selected.`}
        {plan.changed_files.length} changed files.{#if plan.fallback_used} Fallback selection used.{/if}</p>
      {#if plan.selected_tests.length}
        <ul>
          {#each plan.selected_tests as test}
            <Row title={test.file}>
              {#snippet meta()}{[...(test.node_ids ?? []), ...(test.sources ?? [])].join(' · ')}{/snippet}
            </Row>
          {/each}
        </ul>
      {/if}
      <details>
        <summary>Changed files and limits</summary>
        <ul>
          {#each plan.changed_files as file}<li>{file}</li>{/each}
          {#each plan.omitted as item}<li>{item.file || item.path || item.id}: {item.reason}</li>{/each}
          {#each plan.not_assessed as item}<li>{item}</li>{/each}
        </ul>
      </details>
    {/if}
  </details>
</section>

<style>
  section, details, form, label { display: grid; gap: var(--space-2); }
  section { margin-top: var(--space-5); }
  details { padding: var(--space-3); border: 1px solid var(--color-border); border-radius: var(--radius-md); }
  details > :not(summary) { margin-top: var(--space-3); }
  summary { cursor: pointer; }
  form { justify-items: start; }
  label { max-width: 100%; }
  input { min-width: 0; width: 100%; }
  ul { overflow-wrap: anywhere; }
</style>
