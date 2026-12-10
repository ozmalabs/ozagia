<script lang="ts" module>
  export type GateMode = 'evidence' | 'approval' | 'decision' | 'link';
</script>

<script lang="ts">
  import { postJson } from '../../lib/api';
  import { lines, refsProblem, REF_RE, requestKey } from '../../lib/ops';
  import type { Gate, GoalPayload } from '../../lib/types';
  import OperationDialog from '../OperationDialog.svelte';

  /**
   * Evidence, approval requests, decisions and project links. Evidence and
   * decisions keep the console's terminal confirmation: the browser sends the
   * reviewed request, and nothing is written until the operator types the
   * exact phrase in the terminal running the console.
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

  $effect(() => {
    if (open) {
      source = method = evidenceId = refsText = artifact = coverage = detail = '';
      target = actionDigest = expectedBase = '';
      freshness = 'current';
      policy = 'project-operator.v1';
      decision = 'approved';
      const fresh = requestKey(mode);
      key = fresh;
      gateId = `gate-site-${fresh.slice(-12)}`;
    }
  });

  const refs = $derived(lines(refsText));
  const base = $derived({ project_id: goal.project_id, intent_id: goal.intent_id });
  const journal = $derived({ label: 'Journal', value: `${goal.project_name} outcomes journal` });
  const revision = $derived({ label: 'Goal revision', value: `${goal.revision.revision} (${goal.revision.revision_hash.slice(0, 12)}…)` });
  const phrase = $derived(`${decision === 'approved' ? 'APPROVE' : 'REJECT'} ${gate?.gate_id ?? ''}`);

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
          submit: () =>
            postJson('/api/evidence/record', {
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
            }),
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
          submit: () =>
            postJson('/api/decision/record', {
              ...base,
              gate_id: gate?.gate_id,
              revision_hash: gate?.revision_hash,
              decision,
              detail: detail.trim(),
              idempotency_key: key,
            }),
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
          submit: () => postJson('/api/project-link', { ...base, idempotency_key: key }),
        };
    }
  });
</script>

<OperationDialog
  bind:open
  title={spec.title}
  intro={spec.intro}
  problem={spec.problem}
  confirmLabel={spec.confirm}
  waitingLabel={spec.waiting}
  terminal={spec.terminal}
  effects={spec.effects}
  submit={spec.submit}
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
</style>
