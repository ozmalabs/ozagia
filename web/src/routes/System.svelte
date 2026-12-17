<script lang="ts">
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import ChangeReview from '../components/ChangeReview.svelte';
  import FileLedger from '../components/FileLedger.svelte';
  import MaintenancePreview from '../components/MaintenancePreview.svelte';
  import Row from '../components/Row.svelte';
  import { describeError, getJson } from '../lib/api';
  import { href } from '../lib/routes';
  import { session } from '../lib/session.svelte';

  type Finding = { component: string; code: string; message: string };
  type ReportSection = { state?: string; error?: string; report?: unknown };
  type Status = {
    ok: boolean;
    root: string;
    checked_at: string;
    errors: Finding[];
    degraded: Finding[];
  } & Partial<Record<'workspace' | 'resources' | 'files' | 'runtime' | 'daemon' | 'doctor' | 'config', ReportSection>>;

  const sections = [
    ['workspace', 'Workspace'], ['doctor', 'Graph and indexing'], ['daemon', 'Daemon'],
    ['runtime', 'Runtime'], ['resources', 'Resources'], ['files', 'File ledger'], ['config', 'Configuration'],
  ] as const;

  let status = $state<Status | null>(null);
  let error = $state('');
  let busy = $state(false);
  const access = $derived(!!session.value && (session.value.mode !== 'oidc' || session.value.system));

  async function refresh(signal?: AbortSignal) {
    busy = true;
    error = '';
    try {
      status = await getJson<Status>('/api/status', undefined, signal);
    } catch (failure) {
      if (!signal?.aborted) error = describeError(failure);
    } finally {
      busy = false;
    }
  }

  $effect(() => {
    if (!access) return;
    const request = new AbortController();
    refresh(request.signal);
    return () => request.abort();
  });
</script>

<h1 tabindex="-1">System</h1>
<p><a href={href.inference()}>Manage inference</a> · <a href={href.settings('system')}>Deployment details</a></p>
<p class="lead">Check the health of the workspace serving this console.</p>

<section aria-labelledby="health-title">
  <div class="heading">
    <h2 id="health-title">Workspace health</h2>
    {#if access}
      <button type="button" class="button" disabled={busy} onclick={() => refresh()}>Refresh health</button>
    {/if}
  </div>

  {#if session.value && !access}
    <p>Health reports require console system access. Ask a console administrator if you need access.</p>
  {:else if !session.value || (busy && !status)}
    <p class="lead" aria-busy="true">Checking workspace health…</p>
  {/if}
  {#if error}
    <Alert urgent title={status ? 'Could not refresh health; showing the last report' : 'Workspace health is unavailable'}>
      <p>{error}</p>
    </Alert>
  {/if}
  {#if status}
    <div class="health" role="status">
      {#if status.errors.length || !status.ok}
        <Chip label="Health check found errors" tone="danger" />
      {:else if status.degraded.length}
        <Chip label="Degraded" tone="act" />
      {:else}
        <Chip label="No issues reported" tone="ok" />
      {/if}
      <p class="lead">Checked {status.checked_at} · <code>{status.root}</code></p>
    </div>
    {#each [['Errors', status.errors], ['Degraded', status.degraded]] as const as [label, findings]}
      {#if findings.length}
        <h3>{label}</h3>
        <ul class="list">
          {#each findings as finding}
            <Row title={finding.message} level={label === 'Errors' ? 'act' : 'aware'}>
              {#snippet meta()}{finding.component} · {finding.code}{/snippet}
            </Row>
          {/each}
        </ul>
      {/if}
    {/each}
    <details>
      <summary>Inspect health checks</summary>
      {#each sections as [key, label] (key)}
        {@const check = status[key]}
        {#if check}
          <details class="check">
            <summary>{label}{check.state ? ` · ${check.state}` : ''}</summary>
            {#if key === 'doctor'}<p><a href={href.graph()}>Explore code relationships</a></p>{/if}
            {#if key === 'files'}<FileLedger />{/if}
            {#if check.error}<p>{check.error}</p>{/if}
            {#if check.report != null}<pre>{JSON.stringify(check.report, null, 2)}</pre>{/if}
          </details>
        {/if}
      {/each}
    </details>
  {/if}
  {#if access}<MaintenancePreview />{/if}
</section>

{#if access}<ChangeReview />{/if}

<section aria-labelledby="work-title">
  <h2 id="work-title">Follow ongoing work</h2>
  <ul class="list">
    <Row title="Runs" href={href.runs()}>
      {#snippet meta()}Open agent sessions and follow their output{/snippet}
    </Row>
    <Row title="Projects" href={href.projects()}>
      {#snippet meta()}Find goals, work items and recorded decisions{/snippet}
    </Row>
    <Row title="Research" href={href.research()}>
      {#snippet meta()}Browse recorded investigations, sources and evidence{/snippet}
    </Row>
  </ul>
</section>

<details class="reference">
  <summary>Design reference</summary>
  <a href={href.components()}>Components and states</a>
</details>

<style>
  .lead { color: var(--color-text-muted); }
  h1 + p { margin-top: var(--space-2); }

  section {
    display: grid;
    gap: var(--space-3);
    margin-top: var(--space-5);
  }

  .heading {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: var(--space-2);
  }

  .health, .list {
    margin: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
  }

  .health { padding: var(--space-3); }
  .health p { margin-top: var(--space-2); overflow-wrap: anywhere; }
  .list { padding: 0; }
  summary { cursor: pointer; }
  .check, .reference { margin-top: var(--space-4); }
  pre { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>
