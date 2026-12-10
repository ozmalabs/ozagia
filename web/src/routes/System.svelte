<script lang="ts">
  import Row from '../components/Row.svelte';
  import { href } from '../lib/routes';
  import { session } from '../lib/session.svelte';
  import { summary } from '../lib/site.svelte';

  // Operator tools from the classic console. They stay there, out of the
  // daily path, until each one has a reviewed place on the site.
  const CLASSIC = [
    ['Graph', 'Code graph and view apertures'],
    ['Status', 'Repository, graph snapshot and resource status'],
    ['Worktree', 'Worktree and file ledger state'],
    ['Testing', 'Test policy and planned test runs'],
    ['Research', 'Recorded investigations'],
    ['Actions', 'Registered actions and their runtime state'],
    ['Live Runs', 'Runner phases and attempts'],
  ];

  const ENDPOINTS = [
    '/api/site/summary',
    '/api/attention',
    '/api/projects',
    '/api/project-registry',
    '/api/project/intent-events',
    '/api/project/return-to-work',
    '/api/intent/revision-detail',
    '/api/runner-activity',
    '/api/status',
    '/api/apertures',
    '/api/view',
    '/api/worktree',
    '/api/resources',
    '/api/testing/plan',
    '/api/research',
    '/api/files',
    '/api/actions',
  ];
</script>

<h1 tabindex="-1">System</h1>
<p class="lead">Operator tools and reference. Day-to-day work lives under Needs you and Projects.</p>

<section aria-labelledby="system-access">
  <h2 id="system-access">This console</h2>
  {#if summary.value.status === 'ready'}
    <p>
      {session.value?.mode === 'oidc'
        ? `Signed in as ${session.value.principal?.name || session.value.principal?.subject}. ${summary.value.data.writes ? 'Changes follow your role on each project.' : 'This console refuses every write.'}`
        : summary.value.data.writes
          ? 'Reviewed writes are enabled: this console is on loopback and you opened it with its token.'
          : 'Read-only: this console refuses every write. Changes are made from a local workspace.'}
    </p>
  {:else}
    <p class="muted">Reading console settings…</p>
  {/if}
</section>

<section aria-labelledby="system-classic">
  <h2 id="system-classic">Classic console views</h2>
  <ul class="list">
    {#each CLASSIC as [name, purpose] (name)}
      <Row title={name} href="/classic" level="ambient">
        {#snippet meta()}{purpose}{/snippet}
      </Row>
    {/each}
  </ul>
</section>

<section aria-labelledby="system-reference">
  <h2 id="system-reference">Reference</h2>
  <ul class="list">
    <Row title="Components" href={href.components()} level="ambient">
      {#snippet meta()}Attention levels, states and controls in both themes{/snippet}
    </Row>
  </ul>
  <details>
    <summary>Read-only API endpoints</summary>
    <p class="muted">
      Each needs the console token or its cookie, unless the console runs in public read-only mode. Writes use POST
      and are accepted only on loopback.
    </p>
    <ul class="endpoints">
      {#each ENDPOINTS as path (path)}<li><code>{path}</code></li>{/each}
    </ul>
  </details>
</section>

<style>
  .lead,
  .muted {
    color: var(--color-text-muted);
  }

  .lead {
    margin-top: var(--space-2);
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

  summary {
    cursor: pointer;
  }

  .endpoints {
    columns: 2 14rem;
    padding-left: var(--space-4);
    font-size: var(--text-sm);
  }
</style>
