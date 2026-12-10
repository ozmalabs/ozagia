<script lang="ts">
  import EmptyState from '../components/EmptyState.svelte';
</script>

<h1 tabindex="-1">Needs you</h1>

<EmptyState title="This site is being rebuilt">
  <p>
    The ranked list of decisions, failed attempts and drafts that need you arrives in the next phase.
    Until then, the classic console has every current view and operation.
  </p>
  {#snippet action()}
    <a class="button" href="/classic">Open classic console</a>
  {/snippet}
</EmptyState>
