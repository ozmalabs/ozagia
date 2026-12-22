<script lang="ts">
  import Alert from './Alert.svelte';
  import MeshSettings from './MeshSettings.svelte';
  import { describeError, getJson, postJson } from '../lib/api';
  import { clearParked, parkedFor, signInAgain } from '../lib/assurance';
  import { href } from '../lib/routes';
  import { INFERENCE_ROLES, modelSelection } from '../lib/runs';
  import type { InferenceRole, InferenceSelection } from '../lib/types';
  import { session } from '../lib/session.svelte';

  let { area }: { area: 'system' | 'inference' } = $props();
  type System = { workspace: string; public_origin: string | null; sign_in: 'oidc' | 'token'; writes: boolean;
    registry_editable: boolean; projects: number; runner_journals: number };
  type Inference = { state: string; release: string | null; model: string | null; model_source: string;
    timeout_default_s: number; timeout_max_s: number; active_profile?: string | null; previous_profile?: string | null;
    mesh_settings?: boolean; can_switch?: boolean; startup?: InferenceSelection | null; active_session?: string | null; catalog_reported?: boolean;
    opencode_model_editable?: boolean; selection?: InferenceSelection | null;
    profiles?: { id: string; label: string; model: string | null; revision: string }[] };

  let system = $state<System | null>(null);
  let inference = $state<Inference | null>(null);
  let error = $state('');
  let reload = $state(0);
  let setupModel = $state('');
  let catalogDownload = $state('');
  type Preview = { profile_id: string; profile_revision: string; model: string | null; binding_digest: string;
    reauth_ready: boolean; current: { profile_id?: string; model_override: string | null } };
  type ModelPreview = { kind: 'opencode_model'; role: InferenceRole; model: string | null; default_model: string | null;
    binding_digest: string; reauth_ready: boolean; current: InferenceSelection };
  type OpenCodeModels = { default_model: string | null; configured_compaction_model: string | null;
    models: { id: string; name: string }[] };
  let review = $state<Preview | null>(null);
  let modelReview = $state<ModelPreview | null>(null);
  let openCode = $state<OpenCodeModels | null>(null);
  let openCodeError = $state('');
  const roles = Object.keys(INFERENCE_ROLES) as InferenceRole[];
  let selectedRole = $state<InferenceRole>('planner');
  let draftModel = $state<string | null>(null);
  const currentModel = $derived(inference?.selection?.role_models?.[selectedRole] ?? inference?.model ?? '');
  const selectedModel = $derived(draftModel ?? currentModel);
  let switching = $state(false);
  let switchMessage = $state('');
  let resumed = false;
  const endpoint = '/api/system/inference/select';
  const modelEndpoint = '/api/system/inference/opencode';
  const defaultModel = $derived(openCode?.default_model ?? 'Not reported');
  const operator = $derived(!!session.value?.system);

  $effect(() => {
    void reload;
    if (!operator) return;
    const request = new AbortController();
    error = '';
    openCodeError = '';
    if (area === 'system') getJson<System>('/api/system/settings', undefined, request.signal).then((result) => {
      if (!request.signal.aborted) system = result;
    }).catch(failed);
    else getJson<Inference>('/api/system/inference', undefined, request.signal).then((result) => {
      if (!request.signal.aborted) {
        inference = result;
        draftModel = null;
        if (result.state !== 'not_connected') {
          void getJson<OpenCodeModels>(modelEndpoint, undefined, request.signal).then((models) => {
            if (!request.signal.aborted) openCode = models;
          }).catch((failure) => {
            if (!request.signal.aborted) {
              openCode = null;
              openCodeError = describeError(failure);
            }
          });
        }
        if (!resumed) {
          resumed = true;
          const pending = parkedFor('inference', 'shared');
          if (pending && typeof pending.body.profile_id === 'string') void preview(pending.body.profile_id, pending.digest);
          if (pending && pending.endpoint === `${modelEndpoint}/select` && roles.includes(pending.body.role as InferenceRole)
              && (pending.body.model === null || typeof pending.body.model === 'string')) {
            selectedRole = pending.body.role as InferenceRole;
            void previewModel(selectedRole, pending.body.model, pending.digest);
          }
        }
      }
    }).catch(failed);
    function failed(failure: unknown) {
      if (!request.signal.aborted) error = describeError(failure);
    }
    return () => request.abort();
  });

  async function previewModel(role: InferenceRole, model: string | null, priorDigest?: string) {
    switching = true;
    modelReview = null;
    switchMessage = '';
    try {
      modelReview = await getJson<ModelPreview>(`${modelEndpoint}/preview`, model ? { role, model } : { role });
      if (priorDigest && modelReview.binding_digest !== priorDigest) {
        clearParked();
        switchMessage = 'The model selection changed while you signed in. Review the updated selection.';
      }
    } catch (failure) {
      switchMessage = describeError(failure);
    } finally {
      switching = false;
    }
  }

  async function applyModel() {
    if (!modelReview || switching) return;
    switching = true;
    switchMessage = '';
    const { role, model, binding_digest, reauth_ready } = modelReview;
    const body = { role, model, binding_digest };
    try {
      if (!reauth_ready) {
        await signInAgain({ kind: 'inference', scope: 'shared', digest: binding_digest,
          endpoint: `${modelEndpoint}/select`, body, at: Date.now() });
        return;
      }
      await postJson(`${modelEndpoint}/select`, body);
      clearParked();
      modelReview = null;
      switchMessage = model ? `${INFERENCE_ROLES[role]}: ${model} saved.` : `${INFERENCE_ROLES[role]} now follows the OpenCode default.`;
      reload++;
    } catch (failure) {
      clearParked();
      modelReview = null;
      switchMessage = `${describeError(failure)} Refresh status before retrying.`;
    } finally {
      switching = false;
    }
  }

  async function preview(profileId: string, resumedDigest?: string) {
    switching = true;
    review = null;
    switchMessage = '';
    try {
      const next = await getJson<Preview>('/api/system/inference/preview', { profile_id: profileId });
      if (resumedDigest && next.binding_digest !== resumedDigest) {
        clearParked();
        switchMessage = 'The profiles changed while you signed in. Review the updated selection.';
      }
      review = next;
    } catch (failure) {
      switchMessage = describeError(failure);
    } finally {
      switching = false;
    }
  }

  async function apply() {
    if (!review || switching) return;
    switching = true;
    switchMessage = '';
    const { profile_id, binding_digest, reauth_ready } = review;
    const body = { profile_id, binding_digest };
    try {
      if (!reauth_ready) {
        await signInAgain({ kind: 'inference', scope: 'shared', digest: binding_digest, endpoint, body, at: Date.now() });
        return;
      }
      await postJson(endpoint, body);
      clearParked();
      review = null;
      switchMessage = `Profile ${profile_id} selected for new turns.`;
    } catch (failure) {
      clearParked();
      review = null;
      switchMessage = `${describeError(failure)} Check the active profile before retrying.`;
    } finally {
      reload++;
      switching = false;
    }
  }

  function prepareCatalog(event: SubmitEvent) {
    event.preventDefault();
    if (!inference || inference.model_source === 'unreported') return;
    const profiles = [
      { id: 'current', label: 'Current model selection', model: inference.model },
      { id: 'alternate', label: 'Alternate model', model: setupModel },
    ];
    const catalog = JSON.stringify({ schema: 'ozagia.inference_profiles.v1', profiles }, null, 2);
    catalogDownload = `data:application/json;charset=utf-8,${encodeURIComponent(catalog)}`;
  }
</script>

{#if area === 'system'}
  <section aria-labelledby="deployment-title">
    <h2 id="deployment-title">Console configuration</h2>
    <p>Managed by the host configuration that starts this console.</p>
    {#if system}
      <dl>
        <dt>Workspace</dt><dd><code>{system.workspace}</code></dd>
        <dt>Public address</dt><dd>{system.public_origin ?? 'No public address configured'}</dd>
        <dt>Sign-in</dt><dd>{system.sign_in === 'oidc' ? 'OpenID Connect' : 'Console token'}</dd>
        <dt>Writes</dt><dd>{system.writes ? 'Reviewed writes enabled' : 'Read-only'}</dd>
        <dt>Projects</dt><dd>{system.projects} registered · {system.registry_editable ? 'Registry editable' : 'Registration managed by deployment'}</dd>
        <dt>Dedicated runner journals</dt><dd>{system.runner_journals}</dd>
      </dl>
    {/if}
    <p><a href={href.system()}>Open workspace health and maintenance</a></p>
    <h3>Project policy</h3>
    <p>Open a project to review who can start runs, how approvals work, and whether runs require an active quota window.</p>
    <p><a href={href.projects()}>Open Projects</a></p>
  </section>
{:else}
  <section aria-labelledby="service-title">
    <h2 id="service-title">Inference routing</h2>
    {#if inference}
      <dl>
        {#if !inference.opencode_model_editable}
        <dt>Active now</dt>
        <dd>{inference.model_source === 'backend_default' && openCode?.default_model ? `${defaultModel} · OpenCode default` :
          inference.model_source === 'unreported' ? 'Not reported' : modelSelection({
          profile_id: inference.active_profile, model_override: inference.model,
        })}</dd>
        <dt>After restart</dt><dd>{inference.startup && !inference.startup.model_override && openCode?.default_model
          ? `${defaultModel} · follows OpenCode` : modelSelection(inference.startup)}
          {inference.startup && (inference.startup.model_override || !openCode?.default_model)
            ? (inference.opencode_model_editable ? ' · Ozagia startup' : ' · Host configuration') : ''}</dd>
        {/if}
        <dt>Agent status</dt><dd>{inference.state === 'ready' ? 'Ready for new runs' : inference.state === 'busy' ? 'A turn is running' :
          inference.state === 'draining' ? 'Draining: no new runs' : 'Not connected'}</dd>
      </dl>
      {#if openCode}
        <dl>
          <dt>OpenCode default</dt><dd>{defaultModel}</dd>
          <dt>Configured compaction model</dt><dd>{openCode.configured_compaction_model ?? 'No explicit selection reported'}</dd>
        </dl>
      {:else if openCodeError}
        <p role="status">OpenCode model details are unavailable. {openCodeError}</p>
      {:else if inference.state !== 'not_connected'}
        <p role="status">Reading model details from OpenCode…</p>
      {/if}
      {#if inference.active_session}
        <p>Wait for the active turn to finish before switching. <a href={href.run(inference.active_session)}>Open active run</a></p>
      {/if}
      <div><button type="button" class="button" disabled={switching} onclick={() => { catalogDownload = ''; reload++; }}>Refresh status</button></div>
      {#if inference.mesh_settings}
        {#key reload}<MeshSettings writable={!!inference.can_switch && inference.state === 'ready'} />{/key}
      {/if}
      {#if inference.opencode_model_editable}
        <h3>Model assignments</h3>
        <dl>
          {#each roles as role (role)}
            <dt>{INFERENCE_ROLES[role]}</dt>
            <dd>{inference.selection?.role_models?.[role] ?? inference.model ?? `${defaultModel} · OpenCode default`}</dd>
          {/each}
        </dl>
        <p>Assignments apply to new turns and persist across restarts. OpenCode manages the shared default and compaction separately.</p>
        {#if openCode && inference.can_switch}
          <form onsubmit={(event) => { event.preventDefault(); void previewModel(selectedRole, selectedModel || null); }}>
            <label>Role
              <select bind:value={selectedRole} onchange={() => (draftModel = null)}>
                {#each roles as role (role)}<option value={role}>{INFERENCE_ROLES[role]}</option>{/each}
              </select>
            </label>
            <label>Model for this role
              <select value={selectedModel} onchange={(event) => (draftModel = event.currentTarget.value)}>
                <option value="">Follow OpenCode default ({defaultModel})</option>
                {#if currentModel && !openCode.models.some((model) => model.id === currentModel)}
                  <option value={currentModel}>{currentModel} (not in the current inventory)</option>
                {/if}
                {#each openCode.models as model (model.id)}<option value={model.id}>{model.name} · {model.id}</option>{/each}
              </select>
            </label>
            <button type="submit" class="button" disabled={switching || !!inference.active_session || selectedModel === currentModel}>Review model change</button>
          </form>
        {:else if !inference.can_switch}<p>Changing the model requires a named sign-in on a console that accepts writes.</p>{/if}
      {:else if inference.profiles?.length}
        <h3>Configured profiles</h3>
        <p>{inference.can_switch ? 'Switches apply to new turns until the agent restarts.' : 'Switching requires a named sign-in on a console that accepts writes.'}</p>
        <ul>
          {#each inference.profiles as profile (profile.id)}
            <li><strong>{profile.label}</strong>{#if profile.id === inference.active_profile} · Active{/if}
              <br />{profile.model ?? 'Backend chooses the model'}
              {#if inference.can_switch && profile.id !== inference.active_profile}
                <button type="button" class="button" disabled={switching || !!inference.active_session || inference.state === 'busy'}
                  onclick={() => preview(profile.id)}>{profile.id === inference.previous_profile ? 'Review rollback to' : 'Review switch to'} {profile.label}</button>
              {/if}
            </li>
          {/each}
        </ul>
      {:else if inference.catalog_reported && inference.model_source !== 'unreported'}
        <h3>Set up model profiles</h3>
        <p>No profiles are configured. Prepare a catalog that keeps the current selection at startup and adds an alternate you can switch to.</p>
        <form onsubmit={prepareCatalog}>
          <label>Approved provider/model ID
            <input bind:value={setupModel} placeholder="provider/model" maxlength="200" required
              pattern={'[A-Za-z0-9_][A-Za-z0-9_.:+@\\-]*/[A-Za-z0-9_][A-Za-z0-9_./:+@\\-]*'}
              aria-describedby="profile-model-help" oninput={() => (catalogDownload = '')} />
          </label>
          <button type="submit" class="button" data-variant="primary">Prepare catalog</button>
        </form>
        <p id="profile-model-help">Use a model ID already authorized in the agent backend. Do not enter provider credentials here.</p>
        {#if catalogDownload}
          <div class="review">
            <h4>Install on the agent host</h4>
            <ol>
              <li><a href={catalogDownload} download="inference-profiles.json">Download inference-profiles.json</a> and save it on the agent host.</li>
              <li>Add <code>--inference-profiles /absolute/path/inference-profiles.json --inference-profile current</code> to the existing agent service launch command.</li>
              <li>Restart the idle agent service, then refresh this page to review a switch to the alternate model.</li>
            </ol>
          </div>
        {/if}
      {:else if inference.state === 'not_connected'}
        <p>The console has no agent service configured. Connect an agent service on the host, then refresh status.</p>
      {:else}
        <p>This agent does not report a profile catalog. Upgrade the agent service to manage profiles here.</p>
      {/if}
      <details>
        <summary>Agent diagnostics</summary>
        {#if inference.release}<p>Service release: {inference.release}</p>{/if}
        <p>Console time limit: {inference.timeout_default_s} seconds by default · {inference.timeout_max_s} seconds maximum.</p>
        {#each inference.profiles ?? [] as profile (profile.id)}<p><code>{profile.id}@{profile.revision}</code></p>{/each}
      </details>
    {/if}
    {#if modelReview}
      <div class="review" aria-labelledby="model-review">
        <h3 id="model-review">Review model change</h3>
        <p>{INFERENCE_ROLES[modelReview.role]}: from <strong>{modelReview.current.role_models?.[modelReview.role] ?? modelReview.current.model_override ?? modelReview.default_model ?? 'OpenCode default'}</strong>
          to <strong>{modelReview.model ?? `OpenCode default (${modelReview.default_model ?? 'not reported'})`}</strong>.</p>
        <p>This changes new Ozagia turns and the startup selection. Requests approved under the old selection must be requested again.</p>
        <button type="button" class="button" disabled={switching} onclick={applyModel}>{modelReview.reauth_ready ? 'Save model selection' : 'Sign in again to continue'}</button>
        <button type="button" class="button" disabled={switching} onclick={() => { modelReview = null; clearParked(); }}>Cancel review</button>
      </div>
    {/if}
    {#if review}
      <div class="review" aria-labelledby="profile-review">
        <h3 id="profile-review">Review profile selection</h3>
        <p>From {review.current.profile_id ?? review.current.model_override ?? 'Backend default'} to
          <strong>{review.profile_id}</strong> · <code>{review.profile_revision.slice(0, 12)}</code> · {review.model ?? 'Backend default'}.</p>
        <p>This changes new turns until the service restarts. Queued approvals bound to the earlier selection must be requested again.</p>
        <button type="button" class="button" disabled={switching} onclick={apply}>{review.reauth_ready ? 'Confirm profile switch' : 'Sign in again to continue'}</button>
        <button type="button" class="button" disabled={switching} onclick={() => { review = null; clearParked(); }}>Cancel review</button>
      </div>
    {/if}
    <p role="status">{switchMessage}</p>
  </section>
{/if}

{#if error}
  <Alert urgent title="Could not read operator settings"><p>{error}</p></Alert>
  <button class="button" type="button" onclick={() => reload++}>Try again</button>
{:else if operator && !(area === 'system' ? system : inference)}
  <p role="status">Reading operator settings…</p>
{:else if session.value && !operator}
  <p>Deployment and shared inference details require console system access.</p>
{/if}

<style>
  section { display: grid; gap: var(--space-2); margin-block: var(--space-5); }
  section p { color: var(--color-text-muted); }
  dl { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 2fr); gap: var(--space-2); margin: 0; }
  dt { font-weight: 600; }
  dd { margin: 0; overflow-wrap: anywhere; }
  form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--space-2); }
  label { display: grid; gap: var(--space-1); }
  .review { border: 1px solid var(--color-border-strong); border-radius: var(--radius-md); padding: var(--space-3); }
  .review > * + * { margin-top: var(--space-2); }
</style>
