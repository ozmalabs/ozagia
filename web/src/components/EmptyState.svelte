<script lang="ts">
  import type { Snippet } from 'svelte';

  let {
    title,
    children,
    action,
    headingLevel = 2,
  }: { title: string; children?: Snippet; action?: Snippet; headingLevel?: 2 | 3 } = $props();
</script>

<!-- A calm state is a success state: one clear line, then the next useful step. -->
<section class="empty">
  <svelte:element this={`h${headingLevel}`} class="title">{title}</svelte:element>
  {#if children}<div class="text">{@render children()}</div>{/if}
  {#if action}<div class="next">{@render action()}</div>{/if}
</section>

<style>
  .empty {
    display: grid;
    gap: var(--space-3);
    justify-items: start;
    padding: var(--space-6) var(--space-4);
    max-width: 40rem;
  }

  .text {
    color: var(--color-text-muted);
  }
</style>
