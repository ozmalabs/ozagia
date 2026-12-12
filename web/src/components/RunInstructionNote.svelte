<script lang="ts">
  import { runNote } from '../lib/instruction';
  import type { RunPreviewInstruction } from '../lib/types';
  import Alert from './Alert.svelte';

  /**
   * What a run for a goal sends about the goal's instruction map: the digest, the rendered length
   * against the request limit, or why it cannot be sent. An over-limit map offers the one explicit
   * alternative, sending without the map. The choice is never made silently.
   */
  let {
    facts,
    sending = false,
    onsendwithout,
  }: {
    facts: RunPreviewInstruction | null | undefined;
    sending?: boolean;
    onsendwithout?: () => void;
  } = $props();

  const note = $derived(runNote(facts));
</script>

{#if note}
  {#if note.tone === 'urgent'}
    <Alert urgent title="The goal's map is too long to send with this request">
      <p>{note.text}</p>
      {#if note.canSendWithout && onsendwithout}
        <p>
          <button type="button" class="button" disabled={sending} onclick={onsendwithout}>Send without the map</button>
        </p>
      {/if}
    </Alert>
  {:else}
    <p class="instruction-note" data-tone={note.tone}>{note.text}</p>
  {/if}
{/if}

<style>
  .instruction-note {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--color-text-muted);
  }
</style>
