<script lang="ts">
  import {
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
</script>

<section
  aria-label="Pending operation review"
  data-binding-generation={view.bindingGeneration}
  data-revision={view.revision}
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
