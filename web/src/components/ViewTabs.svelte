<script lang="ts">
  import { VIEW_LABELS } from '../lib/research';
  import { INVESTIGATION_VIEWS, type InvestigationView } from '../lib/routes';

  let {
    current,
    hrefFor,
    label = 'Research views',
  }: { current: InvestigationView; hrefFor: (view: InvestigationView) => string; label?: string } = $props();
</script>

<nav class="tabs" aria-label={label}>
  {#each INVESTIGATION_VIEWS as view (view)}
    <a href={hrefFor(view)} aria-current={current === view ? 'page' : undefined}>{VIEW_LABELS[view]}</a>
  {/each}
</nav>

<style>
  .tabs {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-1);
    border-bottom: 1px solid var(--color-border);
  }

  a {
    padding: var(--space-2) var(--space-3);
    color: var(--color-text-muted);
    text-decoration: none;
    border-bottom: 2px solid transparent;
    margin-bottom: -1px;
  }

  a:hover {
    color: var(--color-text);
  }

  a[aria-current='page'] {
    color: var(--color-text);
    border-bottom-color: var(--color-text);
    font-weight: 600;
  }
</style>
