<script lang="ts">
  let {
    value = $bindable(''),
    onsubmit,
    oncommands,
    element = $bindable(),
  }: {
    value?: string;
    /** Called with the trimmed text when the person presses Enter. */
    onsubmit: (text: string) => void;
    /** Called when "/" is typed into an empty composer, as in the TUI. */
    oncommands: () => void;
    element?: HTMLTextAreaElement;
  } = $props();

  function onkeydown(event: KeyboardEvent) {
    if (event.key === '/' && !value) {
      event.preventDefault();
      oncommands();
    } else if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      const text = value.trim();
      if (text) onsubmit(text);
    }
  }

  // Grow with the text up to a few lines, like the TUI composer.
  $effect(() => {
    void value;
    if (!element) return;
    element.style.height = 'auto';
    element.style.height = `${Math.min(element.scrollHeight, 160)}px`;
  });
</script>

<!-- A named form is a landmark, so the composer is reachable by landmark navigation. -->
<form class="composer" aria-label="Composer" onsubmit={(event) => event.preventDefault()}>
  <label for="composer-input" class="visually-hidden">Describe a goal for Ozagia</label>
  <span class="prompt" aria-hidden="true">›</span>
  <textarea
    id="composer-input"
    bind:this={element}
    bind:value
    rows="1"
    placeholder="Describe a goal…"
    aria-describedby="composer-hints"
    {onkeydown}
  ></textarea>
  <p id="composer-hints" class="hints">
    <kbd>Enter</kbd> review · <kbd>Shift</kbd>+<kbd>Enter</kbd> new line · <kbd>/</kbd> commands
  </p>
</form>

<style>
  .composer {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: start;
    gap: var(--space-2) var(--space-3);
    padding: var(--space-3) var(--space-4);
    border-top: 1px solid var(--color-border);
    background: var(--color-bg);
  }

  .prompt {
    color: var(--color-brand);
    font-family: var(--font-mono);
    line-height: 2.25rem;
  }

  textarea {
    font: inherit;
    color: var(--color-text);
    background: var(--color-surface);
    border: 1px solid var(--color-border-strong);
    border-radius: var(--radius-sm);
    padding: var(--space-2) var(--space-3);
    min-height: 2.25rem;
    resize: none;
    overflow-y: auto;
    line-height: 1.4;
  }

  .hints {
    align-self: center;
    color: var(--color-text-muted);
    font-size: var(--text-xs);
    white-space: nowrap;
  }

  @media (max-width: 48rem) {
    .composer {
      grid-template-columns: auto minmax(0, 1fr);
    }

    .hints {
      grid-column: 2;
      white-space: normal;
    }
  }
</style>
