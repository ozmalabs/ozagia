<script lang="ts">
  import { untrack } from 'svelte';
  import { describeError, getJson, postJson } from '../../lib/api';
  import {
    AUTOMATIC_CONDITIONS,
    LEVEL_LABELS,
    REFUSAL_TEXT,
    clearParked,
    parkedFor,
    shortDigest,
    signInAgain,
    type ParkedAssurance,
  } from '../../lib/assurance';
  import { physicalAssertion, webauthnSupported, UNSUPPORTED_TEXT } from '../../lib/webauthn';
  import type { AssuranceLevel, GatePolicyPreview, GatePolicyView } from '../../lib/types';
  import Alert from '../Alert.svelte';
  import OperationDialog from '../OperationDialog.svelte';

  /**
   * The project's gate assurance: the level each decision and evidence record
   * needs, and which gates are stricter. Owners change it here; the level a
   * change needs is shown before it is made.
   */
  let { projectId }: { projectId: string } = $props();

  const LEVELS: AssuranceLevel[] = ['automatic', 'confirm', 'reauthenticate', 'physical', 'terminal'];
  const GATE_RE = /^[A-Za-z0-9][A-Za-z0-9._/@{}~^-]{0,127}$/;
  const MAX_OVERRIDES = 256;

  let view = $state<GatePolicyView | null>(null);
  let loadError = $state<string | null>(null);
  let open = $state(false);
  let decision = $state<AssuranceLevel>('confirm');
  let evidence = $state<AssuranceLevel>('confirm');
  let overridesText = $state('');
  let preview = $state<GatePolicyPreview | null>(null);
  let parked = $state<ParkedAssurance | null>(null);

  /** The gate overrides as typed, or the first problem with them. */
  const overrides = $derived.by(() => {
    const gates: Record<string, AssuranceLevel> = {};
    for (const raw of overridesText.split('\n')) {
      const line = raw.trim();
      if (!line) continue;
      const [gate, level, ...rest] = line.split(/\s+/);
      if (!gate || !level || rest.length) return { gates, problem: `Write each override as "gate-id level": ${line.slice(0, 60)}` };
      if (!GATE_RE.test(gate)) return { gates, problem: `"${gate.slice(0, 40)}" is not a gate ID.` };
      if (!LEVELS.includes(level as AssuranceLevel)) return { gates, problem: `"${level}" is not a level.` };
      if (gate in gates) return { gates, problem: `${gate} is listed twice.` };
      if (LEVELS.indexOf(level as AssuranceLevel) < LEVELS.indexOf(decision)) {
        return { gates, problem: `${gate} may not be looser than the decision level (${LEVEL_LABELS[decision]}).` };
      }
      gates[gate] = level as AssuranceLevel;
    }
    if (Object.keys(gates).length > MAX_OVERRIDES) return { gates, problem: `Use at most ${MAX_OVERRIDES} overrides.` };
    return { gates, problem: null };
  });

  const body = $derived({
    project_id: projectId,
    policy: { decision, evidence, gates: overrides.gates },
    expected_policy_version: view?.policy_version ?? '',
  });

  /** Automatic is chosen anywhere in the new policy: the conditions are shown before the change. */
  const choosesAutomatic = $derived(
    decision === 'automatic' || evidence === 'automatic' || Object.values(overrides.gates).includes('automatic'),
  );

  const blocked = $derived.by((): string | null => {
    if (overrides.problem) return overrides.problem;
    if (!preview) return null;
    if (preview.reason === 'policy_unchanged') return REFUSAL_TEXT.policy_unchanged;
    if (!preview.available) return REFUSAL_TEXT[preview.reason ?? ''] ?? `This change cannot be made here (${preview.reason ?? 'refused'}).`;
    return preview.required_level === 'physical' && !webauthnSupported() ? UNSUPPORTED_TEXT : null;
  });

  /** A missing key is fixed on the account page, so the dialog links there. */
  const blockedLink = $derived(
    preview && !preview.available && preview.reason === 'no_security_key'
      ? { href: '/account', label: 'Open Security keys' }
      : null,
  );

  const confirmLabel = $derived.by(() => {
    if (preview?.required_level === 'reauthenticate' && !preview.reauth_ready) return 'Sign in again to change the policy';
    if (preview?.required_level === 'physical') return 'Change the policy with security key';
    if (parked) return 'Signed in again — change the policy';
    return 'Change the policy';
  });

  async function load(): Promise<void> {
    try {
      view = await getJson<GatePolicyView>('/api/gate/policy', { project_id: projectId });
      loadError = null;
    } catch (failure) {
      view = null;
      loadError = describeError(failure);
      return;
    }
    // A change that was parked for a sign-in resumes here.
    const saved = parkedFor('policy', projectId);
    if (saved && !open) {
      restore(saved);
      open = true;
    }
  }

  function restore(saved: ParkedAssurance) {
    parked = saved;
    const policy = saved.body.policy as { decision: AssuranceLevel; evidence: AssuranceLevel; gates: Record<string, AssuranceLevel> };
    decision = policy.decision;
    evidence = policy.evidence;
    overridesText = Object.entries(policy.gates ?? {})
      .map(([gate, level]) => `${gate} ${level}`)
      .join('\n');
  }

  function startEdit() {
    if (!view) return;
    parked = null;
    preview = null;
    decision = view.policy.decision;
    evidence = view.policy.evidence;
    overridesText = Object.entries(view.policy.gates)
      .map(([gate, level]) => `${gate} ${level}`)
      .join('\n');
    open = true;
  }

  async function prepare(): Promise<void> {
    preview = await postJson<GatePolicyPreview>('/api/gate/policy/preview', body);
    if (parked && parked.digest !== preview.binding_digest) {
      clearParked();
      parked = null;
    }
  }

  async function submit(): Promise<unknown> {
    if (!preview) throw new Error('Review the change first.');
    const sent: Record<string, unknown> = { ...body, binding_digest: preview.binding_digest };
    if (preview.required_level === 'reauthenticate' && !preview.reauth_ready) {
      await signInAgain({
        kind: 'policy',
        scope: projectId,
        digest: preview.binding_digest,
        endpoint: '/api/gate/policy',
        body: sent,
        at: Date.now(),
      });
      return undefined;
    }
    if (preview.required_level === 'physical') {
      // The change is signed by a security key over this exact change digest.
      sent.webauthn = await physicalAssertion(preview.binding_digest);
    }
    try {
      const result = await postJson('/api/gate/policy', sent);
      clearParked();
      parked = null;
      return result;
    } catch (failure) {
      if (preview && (failure as { code?: string }).code === 'reauthentication_required') {
        preview = { ...preview, reauth_ready: false };
      }
      throw failure;
    }
  }

  $effect(() => {
    const id = projectId;
    untrack(() => {
      view = null;
      load();
    });
  });
</script>

<section class="policy" aria-labelledby="policy-title">
  <div class="policy-head">
    <h2 id="policy-title">Gate assurance</h2>
    {#if view?.editable}
      <button type="button" class="button" data-variant="quiet" onclick={startEdit}>Change gate policy</button>
    {/if}
  </div>

  {#if loadError}
    <Alert urgent title="The gate policy could not be read">
      <p>{loadError}</p>
    </Alert>
  {:else if view}
    <p class="muted">
      Decisions and evidence on this project need the level shown below. Confirm asks the approver to confirm;
      Re-authenticate also asks them to sign in again. Physical needs a security key on the approver's account;
      Terminal needs the console's own terminal.
    </p>
    <dl class="facts">
      <dt>Policy version</dt>
      <dd class="num">{view.policy_version}</dd>
      <dt>Gate decisions</dt>
      <dd>{LEVEL_LABELS[view.policy.decision]}</dd>
      <dt>Evidence</dt>
      <dd>{LEVEL_LABELS[view.policy.evidence]}</dd>
      <dt>Stricter gates</dt>
      <dd>
        {#if Object.keys(view.policy.gates).length}
          <ul class="overrides">
            {#each Object.entries(view.policy.gates) as [gate, level] (gate)}
              <li><code>{gate}</code>: {LEVEL_LABELS[level]}</li>
            {/each}
          </ul>
        {:else}
          None
        {/if}
      </dd>
    </dl>
  {:else}
    <p class="muted" aria-busy="true">Reading the gate policy…</p>
  {/if}
</section>

<OperationDialog
  bind:open
  title="Change gate policy"
  intro="A change applies to decisions and evidence recorded after it. Its level is the strictest of the values it touches."
  effects={[
    { label: 'Policy version', value: view?.policy_version ?? '—' },
    { label: 'Gate decisions', value: `${LEVEL_LABELS[view?.policy.decision ?? 'confirm']} → ${LEVEL_LABELS[decision]}` },
    { label: 'Evidence', value: `${LEVEL_LABELS[view?.policy.evidence ?? 'confirm']} → ${LEVEL_LABELS[evidence]}` },
    { label: 'Stricter gates', value: overridesText.trim() || 'none' },
    ...(preview ? [{ label: 'Level this change needs', value: LEVEL_LABELS[preview.required_level] }] : []),
  ]}
  confirmLabel={confirmLabel}
  waitingLabel="Recording…"
  problem={overrides.problem}
  onreview={prepare}
  blocked={blocked}
  {blockedLink}
  assurance={preview ? assuranceFacts : null}
  submit={submit}
  ondone={() => load()}
>
  {#snippet fields()}
    <label for="policy-decision">Gate decisions</label>
    <select id="policy-decision" bind:value={decision}>
      {#each LEVELS as level (level)}<option value={level}>{LEVEL_LABELS[level]}</option>{/each}
    </select>
    <label for="policy-evidence">Evidence</label>
    <select id="policy-evidence" bind:value={evidence}>
      {#each LEVELS as level (level)}<option value={level}>{LEVEL_LABELS[level]}</option>{/each}
    </select>
    <label for="policy-gates">Stricter gates <span class="hint">one per line: gate-id level</span></label>
    <textarea id="policy-gates" rows="4" bind:value={overridesText}></textarea>
    {#if choosesAutomatic}
      <div class="automatic" role="note">
        <p>
          <strong>Automatic:</strong> the policy approves a pending gate when all of these hold. Ozagia records the
          approval under this policy's version, not under a person, and it appears in the inbox as an entry for review.
        </p>
        <ol>
          {#each AUTOMATIC_CONDITIONS as condition (condition)}<li>{condition}</li>{/each}
        </ol>
        <p>
          No approver is involved: once a worker's change and its validation pass, the approval follows, whoever
          requested the gate. A stricter level for one gate also covers any other gate for the same target and action.
        </p>
        <p>Switching a level to automatic needs a fresh sign-in. Evidence is always recorded by a person.</p>
      </div>
    {/if}
  {/snippet}
</OperationDialog>

{#snippet assuranceFacts()}
  {#if preview}
    <dl class="assurance">
      <dt>Level this change needs</dt>
      <dd>{LEVEL_LABELS[preview.required_level]}</dd>
      {#if preview.required_level === 'physical'}
        <dt>Security key</dt>
        <dd>Your key signs this change. Nothing is changed until it does.</dd>
      {/if}
      <dt>Binding digest</dt>
      <dd><abbr title={preview.binding_digest}>{shortDigest(preview.binding_digest)}</abbr></dd>
    </dl>
  {/if}
{/snippet}

<style>
  .policy {
    display: grid;
    gap: var(--space-2);
    margin-top: var(--space-5);
  }

  .policy-head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  h2 {
    margin: 0;
    font-size: var(--text-lg);
  }

  .overrides {
    margin: 0;
    padding-left: var(--space-4);
  }

  .automatic {
    display: grid;
    gap: var(--space-1);
    font-size: var(--text-sm);
  }

  .automatic p,
  .automatic ol {
    margin: 0;
  }

  .assurance {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: var(--space-1) var(--space-4);
    margin: 0;
    font-size: var(--text-sm);
  }

  .assurance dt {
    color: var(--color-text-muted);
  }

  .assurance dd {
    margin: 0;
  }
</style>
