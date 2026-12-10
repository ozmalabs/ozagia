<script lang="ts">
  import { tick, type Snippet } from 'svelte';

  let {
    open = $bindable(false),
    title,
    children,
  }: { open?: boolean; title: string; children?: Snippet } = $props();

  const headingId = `inspector-${Math.random().toString(36).slice(2, 10)}`;
  let panel: HTMLElement | undefined = $state();
  let returnFocus: HTMLElement | null = null;

  // The inspector is non-modal: the page stays usable beside it. Opening moves
  // focus in; closing returns focus to whatever opened it.
  $effect(() => {
    if (open) {
      returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
      tick().then(() => panel?.focus());
    }
  });

  function close() {
    open = false;
    const target = returnFocus;
    returnFocus = null;
    tick().then(() => target?.focus());
  }

  // Escape closes the inspector while focus is inside it.
  function onkeydown(event: KeyboardEvent) {
    if (open && event.key === 'Escape' && panel?.contains(document.activeElement)) {
      event.preventDefault();
      close();
    }
  }
</script>

<svelte:window {onkeydown} />

{#if open}
  <aside class="inspector" aria-labelledby={headingId} bind:this={panel} tabindex="-1">
    <header>
      <h2 id={headingId}>{title}</h2>
      <button type="button" class="button" data-variant="quiet" onclick={close}>
        Close<span class="visually-hidden"> {title}</span>
      </button>
    </header>
    <div class="content">
      {@render children?.()}
    </div>
  </aside>
{/if}

<style>
  .inspector {
    position: fixed;
    inset: var(--topbar-height) 0 0 auto;
    width: min(var(--inspector-width), 100vw);
    display: grid;
    grid-template-rows: auto 1fr;
    background: var(--color-surface-raised);
    border-left: 1px solid var(--color-border);
    box-shadow: var(--shadow-raised);
    z-index: 20;
  }

  .inspector:focus-visible {
    box-shadow: var(--shadow-raised), inset var(--focus-ring);
    border-radius: 0;
  }

  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    border-bottom: 1px solid var(--color-border);
  }

  .content {
    overflow: auto;
    padding: var(--space-4);
    font-size: var(--text-sm);
  }
</style>
