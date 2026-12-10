<script lang="ts">
  import { TONE_SHAPES, type Tone } from '../lib/attention';

  let { label, tone = 'neutral' }: { label: string; tone?: Tone } = $props();
  const shape = $derived(TONE_SHAPES[tone]);
</script>

<!-- State is carried by the text label; the shape repeats it for quick scanning. -->
<span class="chip" data-tone={tone}>
  <svg class="shape" viewBox="0 0 10 10" aria-hidden="true" focusable="false">
    {#if shape === 'diamond'}
      <path d="M5 0.8 9.2 5 5 9.2 0.8 5Z" />
    {:else if shape === 'check'}
      <path d="M1.5 5.2 4 7.6 8.6 2.4" fill="none" stroke-width="1.8" />
    {:else if shape === 'cross'}
      <path d="M2 2 8 8M8 2 2 8" fill="none" stroke-width="1.8" />
    {:else if shape === 'ring'}
      <circle cx="5" cy="5" r="3.2" fill="none" stroke-width="1.6" />
    {:else}
      <circle cx="5" cy="5" r="2.2" />
    {/if}
  </svg>
  {label}
</span>

<style>
  .chip {
    display: inline-flex;
    align-items: center;
    gap: var(--space-1);
    padding: 0 var(--space-2);
    min-height: 1.5rem;
    border: 1px solid var(--color-border);
    border-radius: 999px;
    font-size: var(--text-xs);
    color: var(--color-text-muted);
    white-space: nowrap;
  }

  .shape {
    width: 0.625rem;
    height: 0.625rem;
    fill: currentColor;
    stroke: currentColor;
  }

  [data-tone='act'] {
    color: var(--color-act);
    border-color: var(--color-act);
    font-weight: 600;
  }

  [data-tone='ok'] .shape {
    color: var(--color-ok);
  }

  [data-tone='danger'] {
    color: var(--color-danger);
    border-color: var(--color-danger);
  }

  [data-tone='running'] .shape {
    color: var(--color-running);
  }
</style>
