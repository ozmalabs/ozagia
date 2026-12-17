<script lang="ts">
  import Alert from './Alert.svelte';
  import { describeError, getJson } from '../lib/api';

  type Action = { name: string; description: string };
  type Preview = {
    action: string; state?: string; expected_effect?: string; current_state?: unknown;
    applicable?: boolean; preconditions?: string[]; risks?: string[]; notes?: string[];
    argv?: string[]; manager_call?: unknown; current?: unknown;
  };

  const groups = [['daemon', 'Graph daemon'], ['service', 'Configured services'],
    ['tunnel', 'Configured tunnels'], ['integration', 'Editor integrations']] as const;
  let expanded = $state(false);
  let actions = $state<Action[] | null>(null);
  let group = $state('daemon');
  let choice = $state('');
  let name = $state('');
  let scope = $state('project');
  let maxBytes = $state<number>();
  let wait = $state<number>();
  let idle = $state<number>();
  let live = $state(false);
  let network = $state(false);
  let busy = $state(false);
  let catalogError = $state('');
  let previewError = $state('');
  let report = $state<{ result: Preview; target: string } | null>(null);
  const choices = $derived(actions?.filter((entry) => entry.name.startsWith(`${group}.`)) ?? []);
  const named = $derived((group === 'service' || group === 'tunnel') && !choice.endsWith('.list') && !!choice);
  const integration = $derived(group === 'integration' && !!choice);
  const daemonStart = $derived(choice === 'daemon.ensure' || choice === 'daemon.restart');

  $effect(() => {
    if (!expanded || actions) return;
    const request = new AbortController();
    catalogError = '';
    getJson<Action[]>('/api/actions', undefined, request.signal).then((result) => {
      if (!request.signal.aborted) actions = result;
    }).catch((error) => {
      if (!request.signal.aborted) catalogError = describeError(error);
    });
    return () => request.abort();
  });

  async function preview(event: SubmitEvent) {
    event.preventDefault();
    if (!choice || busy) return;
    busy = true;
    report = null;
    previewError = '';
    const target = (named || integration) && name.trim() ? name.trim() : (groups.find(([id]) => id === group)?.[1] ?? group);
    try {
      const result = await getJson<Preview>('/api/actions', {
        action: choice,
        name: named || integration ? name.trim() || undefined : undefined,
        scope: integration ? scope : undefined,
        max_bytes: choice === 'service.logs' ? maxBytes : undefined,
        wait: daemonStart ? wait : undefined,
        idle_timeout: daemonStart ? idle : undefined,
        live: choice === 'tunnel.start' ? Number(live) : undefined,
        network: choice === 'tunnel.start' ? Number(network) : undefined,
      });
      report = { result, target };
    } catch (error) {
      previewError = describeError(error);
    } finally {
      busy = false;
    }
  }
</script>

<details class="maintenance" bind:open={expanded}>
  <summary>Preview workspace maintenance</summary>
  <p>Check what a host action would do before deciding how to proceed. Nothing is applied from this page.</p>
  {#if catalogError && !actions}
    <Alert urgent title="Could not list maintenance actions"><p>{catalogError}</p></Alert>
    <p>Close and reopen this section to retry.</p>
  {:else if !actions}
    <p role="status">Reading available actions…</p>
  {:else}
    <form onsubmit={preview} oninput={() => { report = null; previewError = ''; }}>
      <fieldset disabled={busy}>
        <legend class="visually-hidden">Maintenance preview inputs</legend>
        <label>Component
          <select bind:value={group} onchange={() => { choice = ''; name = ''; }}>
            {#each groups as [id, label]}<option value={id}>{label}</option>{/each}
          </select>
        </label>
        <label>What would you like to check?
          <select bind:value={choice} required>
            <option value="">Choose an action</option>
            {#each choices as action (action.name)}<option value={action.name}>{action.description}</option>{/each}
          </select>
        </label>
        {#if named}<label>Configured name <input bind:value={name} required /></label>{/if}
        {#if integration}
          <label>Integration{#if choice === 'integration.status'} (optional){/if}
            <input bind:value={name} placeholder="e.g. opencode" required={choice !== 'integration.status'} />
          </label>
          <label>Scope <select bind:value={scope}><option value="project">Project</option><option value="user">User</option></select></label>
        {/if}
        {#if choice === 'service.logs'}<label>Maximum bytes (optional) <input type="number" min="0" max="65536" bind:value={maxBytes} /></label>{/if}
        {#if daemonStart}
          <label>Wait in seconds (optional) <input type="number" min="0" max="600" step="any" bind:value={wait} /></label>
          <label>Idle timeout in seconds (optional) <input type="number" min="0" max="86400" step="any" bind:value={idle} /></label>
        {/if}
        {#if choice === 'tunnel.start'}
          <label><input type="checkbox" bind:checked={live} /> Include live mode in the preview</label>
          <label><input type="checkbox" bind:checked={network} /> Include network access in the preview</label>
        {/if}
        <button class="button" disabled={!choice}>{busy ? 'Preparing preview…' : 'Preview effect'}</button>
      </fieldset>
    </form>
    {#if busy}<p role="status">Preparing preview…</p>{/if}
    {#if previewError}<Alert urgent title="Could not prepare the preview"><p>{previewError}</p></Alert>{/if}
    {#if report}
      {@const result = report.result}
      <section aria-labelledby="preview-result">
        <h3 id="preview-result">Preview for {report.target}</h3>
        <p role="status">{result.expected_effect || result.state || 'Preview ready.'}</p>
        {#if typeof result.current_state === 'string'}<p>Observed state: {result.current_state}</p>{/if}
        {#if result.applicable === false}<p>The action is not applicable in the observed state.</p>{/if}
        {#each [['Preconditions', result.preconditions], ['Risks', result.risks], ['Notes', result.notes]] as const as [label, entries]}
          {#if entries?.length}<h4>{label}</h4><ul>{#each entries as entry}<li>{entry}</li>{/each}</ul>{/if}
        {/each}
        <details>
          <summary>Inspect observations and proposed operation</summary>
          <pre>{JSON.stringify(result, null, 2)}</pre>
        </details>
      </section>
    {/if}
  {/if}
</details>

<style>
  .maintenance { padding: var(--space-3); border: 1px solid var(--color-border); border-radius: var(--radius-md); }
  summary { cursor: pointer; }
  .maintenance > :not(summary), section > :not(h3) { margin-top: var(--space-2); }
  fieldset { display: grid; justify-items: start; gap: var(--space-2); padding: 0; border: 0; min-width: 0; }
  label { display: grid; gap: var(--space-1); max-width: 100%; }
  input, select { max-width: 100%; min-width: 0; }
  pre { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
