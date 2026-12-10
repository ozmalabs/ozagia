<script lang="ts">
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Inspector from '../components/Inspector.svelte';
  import Row from '../components/Row.svelte';

  // Sample content for reviewing components in both themes. Nothing here is
  // read from or written to a journal.
  let inspectorOpen = $state(false);
  let showAlert = $state(true);
</script>

<h1 tabindex="-1">Components</h1>
<p class="lead">Reference samples for each attention level. Switch themes from the top bar to compare.</p>

<section aria-labelledby="levels">
  <h2 id="levels">Rows by attention level</h2>
  <ul class="list">
    <Row title="Approve release gate for REL-42" href="/system/components" level="act">
      {#snippet meta()}Ozagia · waiting 2 h · validation passed{/snippet}
      {#snippet status()}<Chip label="Decision needed" tone="act" />{/snippet}
      {#snippet action()}<button type="button" class="button" data-variant="act">Review</button>{/snippet}
    </Row>
    <Row title="Implement local change" level="aware">
      {#snippet meta()}Investigation agent · 14 calls · 3 edits{/snippet}
      {#snippet status()}<Chip label="Running" tone="running" />{/snippet}
    </Row>
    <Row title="Attempt failed: build project plan" level="aware">
      {#snippet meta()}Ozagia · 40 min ago{/snippet}
      {#snippet status()}<Chip label="Failed" tone="danger" />{/snippet}
      {#snippet action()}<button type="button" class="button">Open</button>{/snippet}
    </Row>
    <Row title="Six projects readable" level="ambient">
      {#snippet status()}<Chip label="Healthy" tone="ok" />{/snippet}
    </Row>
  </ul>
</section>

<section aria-labelledby="chips">
  <h2 id="chips">State chips</h2>
  <p class="chips">
    <Chip label="Queued" />
    <Chip label="Running" tone="running" />
    <Chip label="Succeeded" tone="ok" />
    <Chip label="Failed" tone="danger" />
    <Chip label="Decision needed" tone="act" />
  </p>
</section>

<section aria-labelledby="alerts">
  <h2 id="alerts">Messages</h2>
  {#if showAlert}
    <Alert title="Read-only view" ondismiss={() => (showAlert = false)}>
      <p>Changes are made from a local workspace.</p>
    </Alert>
  {:else}
    <button type="button" class="button" onclick={() => (showAlert = true)}>Show message again</button>
  {/if}
</section>

<section aria-labelledby="inspector">
  <h2 id="inspector">Inspector</h2>
  <p>
    <button type="button" class="button" onclick={() => (inspectorOpen = true)}>Show provenance</button>
  </p>
  <Inspector bind:open={inspectorOpen} title="Provenance">
    <dl>
      <dt>Journal</dt>
      <dd><span class="id">.ozagia/outcomes/journal.jsonl</span></dd>
      <dt>Cursor</dt>
      <dd class="num">422</dd>
      <dt>Revision</dt>
      <dd><span class="id">sha256:9c1e3f0a7b55d2e8c4a1</span></dd>
    </dl>
  </Inspector>
</section>

<section aria-labelledby="empty">
  <h2 id="empty">Calm state</h2>
  <EmptyState title="Nothing needs you" headingLevel={3}>
    <p>Two agents are running. You will see their results here when they finish.</p>
  </EmptyState>
</section>

<style>
  .lead {
    margin-top: var(--space-2);
    color: var(--color-text-muted);
  }

  section {
    margin-top: var(--space-6);
    display: grid;
    gap: var(--space-3);
  }

  .list {
    margin: 0;
    padding: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    overflow: hidden;
    background: var(--color-surface);
  }

  .chips {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
  }

  dl {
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
