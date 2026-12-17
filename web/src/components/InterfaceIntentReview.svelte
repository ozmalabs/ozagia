<script lang="ts">
  import { onMount } from 'svelte';
  import {
    type BindingInvalidationReason,
    type DomBindingView,
    InterfaceIntentAdapter,
  } from '../lib/interface-intent';

  let { adapter }: { adapter: InterfaceIntentAdapter } = $props();
  let view: DomBindingView = $state({
    bindingGeneration: 0,
    revision: 0,
    active: false,
    operations: [],
    selectedId: null,
    confirmation: 'idle',
    message: '',
  });
  let panel: HTMLElement;

  $effect(() => {
    const current = adapter;
    view = current.view;
    return current.subscribe((next) => (view = next));
  });

  function eventFor(operationId: string) {
    return {
      bindingGeneration: view.bindingGeneration,
      revision: view.revision,
      operationId,
    };
  }

  function matchesProjection(): boolean {
    if (!panel || !view.active) return true;
    const list = panel.querySelector('ol[aria-label="Pending operations"]');
    if (!list) return false;
    const rows = Array.from(list.children);
    return rows.length === view.operations.length && rows.every((node, index) => {
      const operation = view.operations[index];
      const button = node.querySelector('button');
      const effect = node.querySelector('p');
      return node instanceof HTMLLIElement &&
        node.dataset.bindingId === operation.id &&
        node.dataset.bindingGeneration === String(view.bindingGeneration) &&
        button?.textContent === operation.label &&
        button?.getAttribute('aria-pressed') === String(view.selectedId === operation.id) &&
        effect?.textContent === operation.effect;
    });
  }

  function focusChanged(event: FocusEvent) {
    if (event.relatedTarget && panel && !panel.contains(event.relatedTarget as Node)) {
      adapter.invalidate('focus-change');
    }
  }

  onMount(() => {
    let checkScheduled = false;
    const observer = new MutationObserver(() => {
      if (checkScheduled) return;
      checkScheduled = true;
      window.setTimeout(() => {
        checkScheduled = false;
        if (!matchesProjection()) adapter.invalidate('dom-mutation');
      }, 0);
    });
    observer.observe(panel, {
      subtree: true,
      childList: true,
      characterData: true,
      attributes: true,
      attributeFilter: ['data-binding-id', 'data-binding-generation', 'aria-pressed'],
    });
    const onWindowBlur = () => adapter.invalidate('focus-change');
    const onReconnect = () => adapter.invalidate('reconnect');
    const onHostInvalidation = (event: Event) => {
      const reason = (event as CustomEvent<unknown>).detail;
      if (
        reason === 'permission-loss' || reason === 'property-change' ||
        reason === 'dom-mutation' || reason === 'focus-change' || reason === 'reconnect'
      ) adapter.invalidate(reason as BindingInvalidationReason);
    };
    window.addEventListener('blur', onWindowBlur);
    window.addEventListener('ozagia:reconnected', onReconnect);
    window.addEventListener('ozagia:binding-invalidated', onHostInvalidation);
    return () => {
      observer.disconnect();
      window.removeEventListener('blur', onWindowBlur);
      window.removeEventListener('ozagia:reconnected', onReconnect);
      window.removeEventListener('ozagia:binding-invalidated', onHostInvalidation);
    };
  });
</script>

<section
  bind:this={panel}
  aria-label="Pending operation review"
  data-binding-generation={view.bindingGeneration}
  data-revision={view.revision}
  onfocusout={focusChanged}
>
  {#if view.active}
    <ol aria-label="Pending operations">
      {#each view.operations as operation (operation.id)}
        <li data-binding-id={operation.id} data-binding-generation={view.bindingGeneration}>
          <button
            type="button"
            aria-pressed={view.selectedId === operation.id}
            onclick={() => adapter.select(eventFor(operation.id))}
          >
            {operation.label}
          </button>
          <p>{operation.effect}</p>
        </li>
      {/each}
    </ol>
    {#if view.selectedId}
      <button
        type="button"
        data-testid="confirm-operation"
        disabled={view.confirmation === 'sending' || view.confirmation === 'unknown' || view.confirmation === 'complete'}
        onclick={() => void adapter.confirm(eventFor(view.selectedId!))}
      >
        Confirm operation
      </button>
    {/if}
    {#if view.confirmation === 'unknown'}
      <button type="button" data-testid="reconcile-operation" onclick={() => void adapter.reconcile()}>
        Check owner outcome
      </button>
    {:else if view.confirmation === 'retry-ready' && view.selectedId}
      <button
        type="button"
        data-testid="retry-operation"
        onclick={() => void adapter.confirm(eventFor(view.selectedId!))}
      >
        Confirm after owner check
      </button>
    {/if}
  {:else}
    <p role="status">{view.message || 'No authorized operation view.'}</p>
  {/if}
  {#if view.message && view.active}
    <p role="status">{view.message}</p>
  {/if}
</section>
