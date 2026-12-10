<script lang="ts">
  import EmptyState from '../components/EmptyState.svelte';
</script>

<h1 tabindex="-1">Research</h1>

<EmptyState title="Investigations move here in a later phase">
  <p>
    You will be able to open an investigation from a list, link it to goals, and follow a claim to its sources and
    evidence. The classic console's Research tab shows recorded investigations today.
  </p>
  {#snippet action()}<a class="button" href="/classic">Open classic console</a>{/snippet}
</EmptyState>
