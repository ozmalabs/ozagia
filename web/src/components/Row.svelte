<script lang="ts">
  import type { Snippet } from 'svelte';
  import type { AttentionLevel } from '../lib/attention';

  let {
    title,
    href,
    level = 'aware',
    meta,
    status,
    action,
  }: {
    title: string;
    href?: string;
    level?: AttentionLevel;
    /** Secondary line: project, age, owner. Kept short. */
    meta?: Snippet;
    /** State chips. */
    status?: Snippet;
    /** The one primary action for this item. */
    action?: Snippet;
  } = $props();
</script>

<li class="row" data-level={level}>
  <div class="body">
    <p class="title">
      {#if href}<a {href}>{title}</a>{:else}{title}{/if}
    </p>
    {#if meta}<p class="meta">{@render meta()}</p>{/if}
  </div>
  {#if status}<div class="status">{@render status()}</div>{/if}
  {#if action}<div class="action">{@render action()}</div>{/if}
</li>

<style>
  .row {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto auto;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border-bottom: 1px solid var(--color-border);
    list-style: none;
  }

  .body {
    min-width: 0;
  }

  .title {
    overflow-wrap: anywhere;
  }

  .title a {
    text-decoration: none;
  }

  .title a:hover {
    text-decoration: underline;
  }

  .meta {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .status {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
    justify-content: flex-end;
  }

  [data-level='act'] {
    background: var(--color-act-surface);
    box-shadow: inset 3px 0 0 var(--color-act);
  }

  [data-level='act'] .title {
    font-weight: 600;
  }

  /* Forced colours drop the accent bar, so the Act row keeps a border. */
  @media (forced-colors: active) {
    [data-level='act'] {
      border-left: 4px solid CanvasText;
    }
  }

  [data-level='ambient'] {
    padding-block: var(--space-2);
    color: var(--color-text-ambient);
    font-size: var(--text-sm);
  }

  [data-level='ambient'] .meta {
    color: var(--color-text-ambient);
  }

  @media (max-width: 40rem) {
    .row {
      grid-template-columns: minmax(0, 1fr);
    }

    .status {
      justify-content: flex-start;
    }
  }
</style>
