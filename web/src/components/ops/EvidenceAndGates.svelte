<script lang="ts" module>
  export type GateMode = 'evidence' | 'approval' | 'decision' | 'link';
</script>

<script lang="ts">
  import { ApiError, getJson, postJson } from '../../lib/api';
  import {
    LEVEL_LABELS,
    REFUSAL_TEXT,
    automaticNote,
    clearParked,
    parkedFor,
    shortDigest,
    signInAgain,
    type ParkedAssurance,
  } from '../../lib/assurance';
  import { gateInstructionText } from '../../lib/instruction';
  import { lines, refsProblem, REF_RE, requestKey } from '../../lib/ops';
  import { session } from '../../lib/session.svelte';
  import { UNSUPPORTED_TEXT, physicalAssertion, webauthnSupported } from '../../lib/webauthn';
  import type { AssurancePreview, Gate, GoalPayload } from '../../lib/types';
  import OperationDialog from '../OperationDialog.svelte';
  import { untrack } from 'svelte';

  /**
   * Evidence, approval requests, decisions and project links.
   *
   * On a signed-in console, evidence and decisions follow the project's gate
   * assurance policy: the site previews the level and the binding digest, the
   * person confirms, and a level that needs a fresh sign-in is parked until
   * they return. On a local token console they keep the terminal confirmation:
   * the browser sends the reviewed request, and nothing is written until the
   * operator types the exact phrase in the terminal running the console.
   */
  let {
    open = $bindable(false),
    mode,
    goal,
    gate = null,
    ondone,
  }: { open?: boolean; mode: GateMode; goal: GoalPayload; gate?: Gate | null; ondone: () => void } = $props();

  const FRESHNESS = ['current', 'stale', 'unknown', 'absent'] as const;
  let source = $state('');
  let method = $state('');
  let freshness = $state<(typeof FRESHNESS)[number]>('current');
  let evidenceId = $state('');
  let refsText = $state('');
  let artifact = $state('');
  let coverage = $state('');
  let detail = $state('');
  let gateId = $state('');
  let target = $state('');
  let actionDigest = $state('');
  let expectedBase = $state('');
  let policy = $state('project-operator.v1');
  let decision = $state<'approved' | 'rejected'>('approved');
  let key = $state('');
  let preview = $state<AssurancePreview | null>(null);
  let parked = $state<ParkedAssurance | null>(null);

  const signedIn = $derived(session.value?.mode === 'oidc');
  const assured = $derived(signedIn && (mode === 'decision' || mode === 'evidence'));

  /** The project, goal and (for a decision) gate that a parked request belongs to. */
  function scopeOf(which: GateMode): string {
    return which === 'decision'
      ? `${goal.project_id}/${goal.intent_id}/${gate?.gate_id ?? ''}`
      : `${goal.project_id}/${goal.intent_id}`;
  }

  function restore(saved: ParkedAssurance) {
    parked = saved;
    const body = saved.body;
    key = String(body.idempotency_key ?? key);
    detail = String(body.detail ?? '');
    if (mode === 'decision') {
      decision = body.decision === 'rejected' ? 'rejected' : 'approved';
    } else {
      source = String(body.source ?? '');
      method = String(body.method ?? '');
      freshness = (FRESHNESS as readonly string[]).includes(String(body.freshness))
        ? (body.freshness as (typeof FRESHNESS)[number])
        : 'current';
      evidenceId = String(body.evidence_id ?? '');
      refsText = Array.isArray(body.refs) ? body.refs.join('\n') : '';
      artifact = String(body.artifact_digest ?? '');
      coverage = String(body.coverage ?? '');
    }
  }

  $effect(() => {
    if (open) {
      untrack(() => {
        source = method = evidenceId = refsText = artifact = coverage = detail = '';
        target = actionDigest = expectedBase = '';
        freshness = 'current';
        policy = 'project-operator.v1';
        decision = 'approved';
        preview = null;
        parked = null;
        const fresh = requestKey(mode);
        key = fresh;
        gateId = `gate-site-${fresh.slice(-12)}`;
        if (assured) {
          const saved = parkedFor(mode === 'decision' ? 'decision' : 'evidence', scopeOf(mode));
          if (saved) restore(saved);
        }
      });
    }
  });

  const refs = $derived(lines(refsText));
  const base = $derived({ project_id: goal.project_id, intent_id: goal.intent_id });
  const journal = $derived({ label: 'Journal', value: `${goal.project_name} outcomes journal` });
  const revision = $derived({ label: 'Goal revision', value: `${goal.revision.revision} (${goal.revision.revision_hash.slice(0, 12)}…)` });
  const phrase = $derived(`${decision === 'approved' ? 'APPROVE' : 'REJECT'} ${gate?.gate_id ?? ''}`);

  /** The request as the console takes it, without the assurance fields. */
  const recordBody = $derived.by((): Record<string, unknown> => {
    if (mode === 'decision') {
      return {
        ...base,
        gate_id: gate?.gate_id,
        revision_hash: gate?.revision_hash,
        decision,
        detail: detail.trim(),
        idempotency_key: key,
      };
    }
    return {
      ...base,
      revision_hash: goal.revision.revision_hash,
      evidence_id: evidenceId.trim() || null,
      source: source.trim(),
      method: method.trim() || null,
      freshness,
      refs,
      artifact_digest: artifact.trim() || null,
      coverage: coverage.trim() || null,
      detail: detail.trim() || null,
      idempotency_key: key,
    };
  });

  const endpoint = $derived(mode === 'decision' ? '/api/decision/record' : '/api/evidence/record');

  /** Ask the console what this write would be bound to, at its current level. */
  async function prepare(): Promise<void> {
    preview =
      mode === 'decision'
        ? await getJson<AssurancePreview>('/api/gate/assurance', {
            project_id: goal.project_id,
            intent_id: goal.intent_id,
            gate_id: gate?.gate_id,
            decision,
          })
        : await postJson<AssurancePreview>('/api/evidence/assurance', recordBody);
    if (parked && parked.digest !== preview.binding_digest) {
      // The gate or the policy changed since the sign-in: start the review again.
      clearParked();
      parked = null;
    }
  }

  async function sendAssured(): Promise<unknown> {
    if (!preview) throw new Error('Review the request first.');
    // Always send what the form shows now: a rationale edited after the
    // sign-in is what gets recorded, and the digest is the preview's.
    const body: Record<string, unknown> = {
      ...recordBody,
      assurance_policy_version: preview.assurance_policy_version,
      binding_digest: preview.binding_digest,
    };
    if (preview.level === 'reauthenticate' && !preview.reauth_ready) {
      await signInAgain({
        kind: mode === 'decision' ? 'decision' : 'evidence',
        scope: scopeOf(mode),
        digest: preview.binding_digest,
        endpoint,
        body,
        at: Date.now(),
      });
      return undefined;
    }
    if (preview.level === 'physical') {
      // The security key signs this request's digest; the console checks the signature.
      body.webauthn = await physicalAssertion(preview.binding_digest);
    }
    try {
      const result = await postJson(endpoint, body);
      clearParked();
      parked = null;
      return result;
    } catch (failure) {
      // The grant has gone (it lasts five minutes and works once): ask for a new sign-in.
      if (failure instanceof ApiError && failure.code === 'reauthentication_required' && preview) {
        preview = { ...preview, reauth_ready: false };
      }
      throw failure;
    }
  }

  const assuredLabel = $derived.by(() => {
    const noun = mode === 'decision' ? 'decision' : 'evidence';
    if (!preview) return `Record ${noun}`;
    if (preview.level === 'reauthenticate' && !preview.reauth_ready) return `Sign in again to record ${noun}`;
    if (parked) return `Signed in again — record ${noun}`;
    if (preview.level === 'physical') return `Record ${noun} with security key`;
    return `Record ${noun}`;
  });

  const blockedReason = $derived.by((): string | null => {
    if (!assured || !preview) return null;
    if (!preview.available) {
      return REFUSAL_TEXT[preview.reason ?? ''] ?? `This write cannot be recorded here (${preview.reason ?? 'refused'}).`;
    }
    return preview.level === 'physical' && !webauthnSupported() ? UNSUPPORTED_TEXT : null;
  });

  /** A missing key is fixed on the account page, so the dialog links there. */
  const blockedLink = $derived(
    assured && preview && !preview.available && preview.reason === 'no_security_key'
      ? { href: '/account', label: 'Open Security keys' }
      : null,
  );

  const spec = $derived.by(() => {
    switch (mode) {
      case 'evidence':
        return {
          title: 'Record evidence',
          intro: 'Records your evidence claim against the current revision. The console does not verify it independently.',
          confirm: 'Send for terminal confirmation',
          waiting: 'Waiting for the terminal…',
          terminal:
            'The terminal running the console shows this claim and a RECORD EVIDENCE phrase with a digest. Type it there exactly; nothing is recorded until it matches.',
          effects: [
            journal,
            revision,
            { label: 'Source / method', value: `${source.trim()} / ${method.trim() || '—'}` },
            { label: 'Freshness', value: freshness },
            { label: 'Evidence ID', value: evidenceId.trim() || 'none' },
            { label: 'References', value: refs.join('\n') },
            { label: 'Artifact', value: artifact.trim() || 'none' },
            { label: 'Coverage', value: coverage.trim() || 'none' },
            { label: 'Detail', value: detail.trim() || 'none' },
          ],
          problem: !source.trim()
            ? 'Name the evidence source.'
            : source.length > 128 || method.length > 128
              ? 'Keep source and method under 128 characters.'
              : evidenceId.trim() && !REF_RE.test(evidenceId.trim())
                ? 'The evidence ID uses characters a reference cannot.'
                : refsProblem(refs, { min: 1, max: 32 }),
          problemField: !source.trim() || source.length > 128 ? 'ev-source' : method.length > 128 ? 'ev-method' : evidenceId.trim() && !REF_RE.test(evidenceId.trim()) ? 'ev-id' : refsProblem(refs, { min: 1, max: 32 }) ? 'ev-refs' : null,
          submit: () => postJson(endpoint, recordBody),
        };
      case 'approval':
        return {
          title: 'Request approval',
          intro:
            'Creates a required gate on the current revision. It does not approve anything; a decision is recorded separately.',
          confirm: 'Create gate',
          waiting: 'Recording…',
          terminal: null,
          effects: [
            journal,
            revision,
            { label: 'Gate', value: gateId.trim() },
            { label: 'Target', value: target.trim() },
            { label: 'Action digest', value: actionDigest.trim() },
            { label: 'Expected base', value: expectedBase.trim() },
            { label: 'Policy', value: policy.trim() },
            { label: 'Validation evidence', value: refs.join('\n') },
            { label: 'Detail', value: detail.trim() },
          ],
          problem:
            [gateId, target, actionDigest, expectedBase].some((v) => !REF_RE.test(v.trim()))
              ? 'Gate, target, action digest and expected base are required references.'
              : !policy.trim()
                ? 'Name the policy version.'
                : !detail.trim()
                  ? 'Describe what is being approved.'
                  : refsProblem(refs, { min: 1, max: 32, label: 'validation evidence references' }),
          problemField: [gateId, target, actionDigest, expectedBase].some((v) => !REF_RE.test(v.trim())) ? 'gate-id' : !policy.trim() ? 'gate-policy' : !detail.trim() ? 'gate-detail' : null,
          submit: () =>
            postJson('/api/approval/request', {
              ...base,
              gate_id: gateId.trim(),
              revision_hash: goal.revision.revision_hash,
              target: target.trim(),
              action_digest: actionDigest.trim(),
              expected_base: expectedBase.trim() || null,
              policy_version: policy.trim(),
              evidence_refs: refs,
              detail: detail.trim(),
              idempotency_key: key,
            }),
        };
      case 'decision':
        return {
          title: 'Record a decision',
          intro: 'Approves or rejects the pending gate on the current revision.',
          confirm: 'Send for terminal confirmation',
          waiting: 'Waiting for the terminal…',
          terminal: `After you send this, type exactly ${phrase} in the terminal running the console. Nothing is recorded until it matches.`,
          effects: [
            journal,
            revision,
            { label: 'Gate', value: gate?.gate_id ?? '' },
            { label: 'Target', value: gate?.target ?? '—' },
            { label: 'Action digest', value: gate?.action_digest ?? '—' },
            { label: 'Expected base', value: gate?.expected_base ?? '—' },
            { label: 'Policy', value: gate?.policy_version ?? '—' },
            { label: 'Required evidence', value: (gate?.evidence_refs ?? []).join('\n') || '—' },
            { label: 'Decision', value: decision },
            { label: 'Rationale', value: detail.trim() },
          ],
          problem: !gate ? 'There is no pending gate.' : !detail.trim() ? 'Give the reason for the decision.' : null,
          problemField: !gate ? null : !detail.trim() ? 'decision-detail' : null,
          submit: () => postJson(endpoint, recordBody),
        };
      case 'link':
      default:
        return {
          title: 'Link to this project',
          intro: `Adds a primary link from this goal to ${goal.project_name}, so it shows in the project and its inbox.`,
          confirm: 'Record link',
          waiting: 'Recording…',
          terminal: null,
          effects: [journal, { label: 'Goal', value: goal.revision.requested_outcome }, { label: 'Project', value: goal.project_name }],
          problem: null,
          problemField: null,
          submit: () => postJson('/api/project-link', { ...base, idempotency_key: key }),
        };
    }
  });
</script>

{#snippet assuranceFacts()}
  {#if preview}
    <dl class="assurance">
      <dt>Assurance</dt>
      <dd>{LEVEL_LABELS[preview.level] ?? preview.level}</dd>
      <dt>Policy version</dt>
      <dd>{preview.assurance_policy_version}</dd>
      <dt>Binding digest</dt>
      <dd><abbr title={preview.binding_digest}>{shortDigest(preview.binding_digest)}</abbr></dd>
      {#if preview.level === 'reauthenticate'}
        <dt>Signed in again</dt>
        <dd>{preview.reauth_ready ? 'yes, for this request' : 'not yet'}</dd>
      {/if}
    </dl>
    {#if mode === 'decision' && gateInstructionText(preview.instruction)}
      <p class="terminal" data-testid="gate-instruction">{gateInstructionText(preview.instruction)}</p>
    {/if}
    {#if preview.available && preview.level === 'physical'}
      <p class="terminal">
        <strong>Security key:</strong> your key will ask you to confirm. Nothing is recorded until it signs {mode === 'decision' ? 'this gate, its revision and your decision' : 'this evidence claim for the current revision'}.
      </p>
    {/if}
    {#if preview.available && preview.level === 'reauthenticate' && !preview.reauth_ready}
      <p class="terminal">
        <strong>Sign in again:</strong> this level needs a fresh sign-in. You will return here to finish.
      </p>
    {/if}
    {#if preview.available && preview.level === 'automatic'}
      <p class="terminal">{automaticNote(mode === 'decision' ? 'decision' : 'evidence')}</p>
    {/if}
  {/if}
{/snippet}

<OperationDialog
  bind:open
  title={spec.title}
  intro={spec.intro}
  problem={spec.problem}
  problemField={spec.problemField}
  confirmLabel={assured ? assuredLabel : spec.confirm}
  waitingLabel={spec.waiting}
  terminal={assured ? null : spec.terminal}
  effects={spec.effects}
  submit={assured ? sendAssured : spec.submit}
  onreview={assured ? prepare : null}
  assurance={assured ? assuranceFacts : null}
  blocked={blockedReason}
  {blockedLink}
  {ondone}
>
  {#snippet fields()}
    {#if mode === 'evidence'}
      <label for="ev-source">Source</label>
      <input id="ev-source" bind:value={source} maxlength="128" />
      <label for="ev-method">Method <span class="hint">optional</span></label>
      <input id="ev-method" bind:value={method} maxlength="128" />
      <label for="ev-freshness">Freshness</label>
      <select id="ev-freshness" bind:value={freshness}>
        {#each FRESHNESS as value (value)}<option {value}>{value}</option>{/each}
      </select>
      <label for="ev-refs">References <span class="hint">one per line</span></label>
      <textarea id="ev-refs" rows="3" bind:value={refsText}></textarea>
      <label for="ev-id">Evidence ID <span class="hint">optional</span></label>
      <input id="ev-id" bind:value={evidenceId} maxlength="128" />
      <label for="ev-artifact">Artifact digest or reference <span class="hint">optional</span></label>
      <input id="ev-artifact" bind:value={artifact} maxlength="512" />
      <label for="ev-coverage">Coverage <span class="hint">optional</span></label>
      <textarea id="ev-coverage" rows="2" bind:value={coverage} maxlength="512"></textarea>
      <label for="ev-detail">Detail <span class="hint">optional</span></label>
      <textarea id="ev-detail" rows="2" bind:value={detail} maxlength="4000"></textarea>
    {:else if mode === 'approval'}
      <label for="gate-id">Gate ID</label>
      <input id="gate-id" bind:value={gateId} maxlength="128" />
      <label for="gate-target">What needs approval</label>
      <input id="gate-target" bind:value={target} maxlength="128" />
      <label for="gate-digest">Action digest or stable reference</label>
      <input id="gate-digest" bind:value={actionDigest} maxlength="128" />
      <label for="gate-base">Expected base</label>
      <input id="gate-base" bind:value={expectedBase} maxlength="128" />
      <label for="gate-policy">Policy version</label>
      <input id="gate-policy" bind:value={policy} maxlength="128" />
      <label for="gate-refs">Current validation evidence <span class="hint">one reference per line</span></label>
      <textarea id="gate-refs" rows="3" bind:value={refsText}></textarea>
      <label for="gate-detail">Detail</label>
      <textarea id="gate-detail" rows="3" bind:value={detail} maxlength="4000"></textarea>
    {:else if mode === 'decision'}
      <fieldset class="choice">
        <legend>Decision on {gate?.gate_id}</legend>
        <label><input type="radio" value="approved" bind:group={decision} /> Approve</label>
        <label><input type="radio" value="rejected" bind:group={decision} /> Reject</label>
      </fieldset>
      <label for="decision-detail">Reason</label>
      <textarea id="decision-detail" rows="3" bind:value={detail} maxlength="4000"></textarea>
    {:else}
      <p class="hint">Review the link on the next step.</p>
    {/if}
  {/snippet}
</OperationDialog>

<style>
  .choice {
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    padding: var(--space-2) var(--space-3);
    display: flex;
    gap: var(--space-4);
  }

  legend {
    font-size: var(--text-sm);
    font-weight: 600;
  }

  .choice label {
    margin: 0;
    font-weight: 400;
    display: flex;
    gap: var(--space-2);
    align-items: center;
  }

  .choice input {
    min-height: auto;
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
    overflow-wrap: anywhere;
  }
</style>
