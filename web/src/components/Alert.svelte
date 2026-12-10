<script lang="ts">
  import type { Snippet } from 'svelte';

  let {
    urgent = false,
    title,
    children,
    ondismiss,
  }: {
    /** Urgent alerts use role="alert"; others are polite status messages. */
    urgent?: boolean;
    title: string;
    children?: Snippet;
    ondismiss?: () => void;
  } = $props();
</script>

<!--
  Follows the WAI-ARIA alert pattern: announced without taking focus.
  Dismissing hides this presentation only; it does not resolve anything.
-->
<div class="alert" role={urgent ? 'alert' : 'status'} data-urgent={urgent}>
  <div class="content">
    <p class="title">{title}</p>
    {#if children}<div class="text">{@render children()}</div>{/if}
  </div>
  {#if ondismiss}
    <button type="button" class="button" data-variant="quiet" onclick={ondismiss}>
      Hide<span class="visually-hidden"> message: {title}</span>
    </button>
  {/if}
</div>

<style>
  .alert {
    display: flex;
    gap: var(--space-3);
    align-items: flex-start;
    justify-content: space-between;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface);
  }

  [data-urgent='true'] {
    border-color: var(--color-act);
    background: var(--color-act-surface);
  }

  .title {
    font-weight: 600;
  }

  .text {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }
</style>
