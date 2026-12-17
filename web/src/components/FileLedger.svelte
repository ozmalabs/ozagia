<script lang="ts">
  import Alert from './Alert.svelte';
  import Row from './Row.svelte';
  import { describeError, getJson } from '../lib/api';

  type Record = { path: string; classification: string; status: string; reason?: string; session?: string; hash?: string };
  type Ledger = { ledger: { path: string; present: boolean }; records: Record[]; orphans: Record[];
    counts: { records_limit: number; orphans: number; orphans_shown: number } };
  let ledger = $state<Ledger | null>(null);
  let busy = $state(false);
  let error = $state('');
  let all = $state(false);

  async function load() {
    busy = true;
    error = '';
    ledger = null;
    try {
      ledger = await getJson<Ledger>('/api/files', { status: all ? 'all' : 'active' });
    } catch (failure) {
      error = describeError(failure);
    } finally {
      busy = false;
    }
  }
</script>

<details>
  <summary>Inspect created files</summary>
  <p>Review files recorded by Ozagia, including orphaned files that may need attention.</p>
  <form onsubmit={(event) => { event.preventDefault(); void load(); }}>
    <label><input type="checkbox" bind:checked={all} /> Include inactive records</label>
    <button class="button" disabled={busy}>{busy ? 'Reading ledger…' : 'Read file ledger'}</button>
  </form>
  {#if error}<Alert urgent title="Could not read the file ledger"><p>{error}</p></Alert>{/if}
  {#if ledger}
    <p role="status">{ledger.ledger.present ? `${ledger.records.length} records shown · ${ledger.counts.orphans} orphans` : 'No file ledger has been recorded.'}</p>
    {#if ledger.orphans.length}
      <h3>Orphaned files</h3>
      <ul>{#each ledger.orphans as record}{@render row(record)}{/each}</ul>
      {#if ledger.counts.orphans > ledger.counts.orphans_shown}<p>Showing {ledger.counts.orphans_shown} of {ledger.counts.orphans} orphans.</p>{/if}
    {/if}
    {#if ledger.records.length}
      <details>
        <summary>Ledger records</summary>
        <ul>{#each ledger.records as record}{@render row(record)}{/each}</ul>
        {#if ledger.records.length >= ledger.counts.records_limit}<p>The report reached its record limit.</p>{/if}
      </details>
    {/if}
  {/if}
</details>

{#snippet row(record: Record)}
  <Row title={record.path}>
    {#snippet meta()}{record.classification} · {record.status}{#if record.reason} · {record.reason}{/if}{/snippet}
  </Row>
{/snippet}

<style>
  details > :not(summary) { margin-top: var(--space-2); }
  summary { cursor: pointer; }
  form { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  ul { padding: 0; overflow-wrap: anywhere; }
</style>
