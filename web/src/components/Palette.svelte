<script lang="ts" module>
  export interface Command {
    id: string;
    /** Same names as the TUI where a command exists there, e.g. "/open". */
    label: string;
    hint?: string;
    run: () => void;
  }
</script>

<script lang="ts">
  import { tick } from 'svelte';
  import { fuzzyFilter } from '../lib/fuzzy';

  let { open = $bindable(false), commands }: { open?: boolean; commands: readonly Command[] } = $props();

  const listId = 'palette-options';
  let dialog: HTMLDialogElement | undefined = $state();
  let input: HTMLInputElement | undefined = $state();
  let query = $state('');
  let selected = $state(0);
  const matches = $derived(fuzzyFilter(query, commands, (c) => `${c.label} ${c.hint ?? ''}`));

  $effect(() => {
    if (!dialog) return;
    if (open && !dialog.open) {
      query = '';
      selected = 0;
      dialog.showModal();
      tick().then(() => input?.focus());
    } else if (!open && dialog.open) {
      dialog.close();
    }
  });

  $effect(() => {
    // Keep the selection inside the filtered list.
    if (selected >= matches.length) selected = Math.max(0, matches.length - 1);
  });

  function choose(command: Command | undefined) {
    if (!command) return;
    open = false;
    command.run();
  }

  function onkeydown(event: KeyboardEvent) {
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      selected = matches.length ? (selected + 1) % matches.length : 0;
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      selected = matches.length ? (selected - 1 + matches.length) % matches.length : 0;
    } else if (event.key === 'Enter') {
      event.preventDefault();
      choose(matches[selected]);
    }
  }
</script>

<!-- Native modal dialog: it traps focus, closes on Escape and restores focus. -->
<dialog bind:this={dialog} class="palette" aria-label="Commands" onclose={() => (open = false)}>
  <div class="field">
    <label for="palette-input" class="visually-hidden">Search commands</label>
    <span class="prompt" aria-hidden="true">/</span>
    <input
      id="palette-input"
      bind:this={input}
      bind:value={query}
      role="combobox"
      aria-expanded="true"
      aria-controls={listId}
      aria-autocomplete="list"
      aria-activedescendant={matches.length ? `palette-option-${matches[selected].id}` : undefined}
      autocomplete="off"
      spellcheck="false"
      placeholder="Type a command or place"
      {onkeydown}
    />
  </div>
  <!-- A listbox holds only options. The empty result is announced outside it. -->
  <ul id={listId} role="listbox" aria-label="Matching commands">
    {#each matches as command, index (command.id)}
      <!-- Options are chosen from the input with arrow keys; pointer users can click. -->
      <!-- svelte-ignore a11y_click_events_have_key_events -->
      <li
        id={`palette-option-${command.id}`}
        role="option"
        aria-selected={index === selected}
        onclick={() => choose(command)}
        onmousemove={() => (selected = index)}
      >
        <span class="label">{command.label}</span>
        {#if command.hint}<span class="hint">{command.hint}</span>{/if}
      </li>
    {/each}
  </ul>
  {#if matches.length === 0}
    <p class="none" role="status">No matching commands</p>
  {/if}
  <p class="keys" aria-hidden="true"><kbd>↑</kbd><kbd>↓</kbd> select · <kbd>Enter</kbd> run · <kbd>Esc</kbd> close</p>
</dialog>

<style>
  .palette {
    width: min(36rem, calc(100vw - 2rem));
    margin-top: 12vh;
    padding: 0;
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-md);
    background: var(--color-surface-raised);
    color: var(--color-text);
    box-shadow: var(--shadow-raised);
  }

  .palette::backdrop {
    background: var(--color-scrim);
  }

  .field {
    display: flex;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-3) var(--space-4);
    border-bottom: 1px solid var(--color-border);
  }

  .prompt {
    color: var(--color-text-muted);
    font-family: var(--font-mono);
  }

  input {
    flex: 1;
    border: none;
    background: transparent;
    min-height: 2rem;
    padding: 0;
  }

  /* The field, not the bare input, shows focus: the input itself has no frame. */
  .field:focus-within {
    box-shadow: inset 0 0 0 2px var(--color-focus);
  }

  input:focus-visible {
    box-shadow: none;
    outline: none;
  }

  ul {
    margin: 0;
    padding: var(--space-2) 0;
    max-height: 22rem;
    overflow: auto;
  }

  li {
    display: flex;
    justify-content: space-between;
    gap: var(--space-4);
    padding: var(--space-2) var(--space-4);
    list-style: none;
    cursor: pointer;
  }

  li[aria-selected='true'] {
    background: var(--color-surface);
    box-shadow: inset 3px 0 0 var(--color-text);
  }

  /* Forced colours drop the background and the bar, so the selected option gets an outline. */
  @media (forced-colors: active) {
    li[aria-selected='true'] {
      outline: 2px solid CanvasText;
      outline-offset: -2px;
    }
  }

  .label {
    font-family: var(--font-mono);
    font-size: var(--text-sm);
  }

  .hint,
  .none {
    color: var(--color-text-muted);
    font-size: var(--text-sm);
  }

  .none {
    margin: 0;
    padding: var(--space-2) var(--space-4);
  }

  .keys {
    padding: var(--space-2) var(--space-4);
    border-top: 1px solid var(--color-border);
    color: var(--color-text-muted);
    font-size: var(--text-xs);
  }
</style>
