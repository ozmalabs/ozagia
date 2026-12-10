<script lang="ts">
  import EmptyState from '../components/EmptyState.svelte';
</script>

<h1 tabindex="-1">Page not found</h1>

<EmptyState title="Nothing lives at this address">
  <p>The link may be from an older version of the site.</p>
  {#snippet action()}
    <a class="button" href="/">Go to Home</a>
  {/snippet}
</EmptyState>
