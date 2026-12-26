<script lang="ts">
  import { onDestroy, onMount } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import Row from '../components/Row.svelte';
  import RunnerActivity from '../components/RunnerActivity.svelte';
  import { session } from '../lib/session.svelte';
  import RunInstructionNote from '../components/RunInstructionNote.svelte';
  import { ApiError, describeError, randomId } from '../lib/api';
  import { LEVEL_LABELS, REFUSAL_TEXT, clearParked, parkedFor, type ParkedAssurance } from '../lib/assurance';
  import { href } from '../lib/routes';
  import { navigate } from '../lib/router.svelte';
  import { assureRun } from '../lib/run-assure';
  import { readRunTimeout } from '../lib/run-preferences';
  import { modelSelection } from '../lib/runs';
  import { cancelRequest, decideRequest, goalFields, loadRequests, loadRuns, previewRun, startRun } from '../lib/run-api';
  import {
    REQUEST_STATUS_LABELS,
    hasHiddenCharacters,
    markHiddenCharacters,
    requestTone,
    requestedNotice,
    sendOutcome,
  } from '../lib/run-copy';
  import {
    errorCopy,
    requestError,
    serviceSummary,
    stateLabel,
    stateTone,
    timeoutError,
    timeoutText,
    unavailable,
    updatedText,
  } from '../lib/runs';
  import type { RunLevel, RunPreview, RunPreviewInstruction, RunRequestView, RunRequests, RunsOverview } from '../lib/types';

  type Load =
    | { status: 'loading' }
    | { status: 'ready'; data: RunsOverview }
    | { status: 'error'; message: string };

  // Refresh the list while the page is open; the run page has the live output.
  const REFRESH_MS = 5000;

  /** The goal this composer starts runs for, from the goal page's link. Its runs send the goal's map. */
  let { goal }: { goal?: { projectId: string; intentId: string } } = $props();

  let load = $state<Load>({ status: 'loading' });
  let requests = $state<RunRequests | null>(null);
  // What the goal's map would do with the request as typed, refreshed as the person types.
  let goalFacts = $state<RunPreviewInstruction | null>(null);
  let text = $state('');
  let timeout = $state(readRunTimeout());
  let sending = $state(false);
  let deciding = $state<string | null>(null);
  let notice = $state<{ urgent: boolean; text: string } | null>(null);
  // The idempotency key is kept while the same request is retried, so a
  // retry after a slow answer cannot start a second run.
  let attempt = $state<{ text: string; timeout: number; key: string } | null>(null);
  let now = $state(Date.now());

  const limits = $derived(load.status === 'ready' ? load.data.limits : undefined);
  const textError = $derived(limits ? requestError(text, limits.request_max) : null);
  const timeoutProblem = $derived(limits ? timeoutError(timeout, limits.timeout_max_s) : null);
  const canStart = $derived(load.status === 'ready' && load.data.available && !!load.data.can_start);
  const busy = $derived(load.status === 'ready' && !!load.data.service?.busy);
  const sendsForApproval = $derived(load.status === 'ready' && !!load.data.policy?.sends_for_approval);
  const sendLabel = $derived(sendsForApproval ? 'Send for approval' : 'Start run');
  const mine = $derived((requests?.requests ?? []).filter((request) => request.requester.mine));
  const waiting = $derived((requests?.requests ?? []).filter((request) => request.can_decide));

  let resumed = false;

  async function refresh() {
    try {
      load = { status: 'ready', data: await loadRuns() };
    } catch (error) {
      load = { status: 'error', message: error instanceof ApiError ? errorCopy(error.code, error.message) : describeError(error) };
      return;
    }
    if (!resumed) {
      resumed = true;
      // A start that was parked for a sign-in resumes here, one click from being sent again.
      const parked = parkedFor('run', pageScope());
      if (parked) {
        text = String(parked.body.request ?? '');
        timeout = Number(parked.body.timeout_seconds ?? timeout);
        attempt = { text, timeout, key: String(parked.body.idempotency_key ?? randomId()) };
        notice = { urgent: false, text: 'Signed in again. Choose the button below to send the request.' };
      }
    }
    try {
      requests = await loadRequests();
    } catch {
      requests = null;
    }
  }

  let timer: ReturnType<typeof setInterval> | undefined;
  onMount(() => {
    void refresh();
    timer = setInterval(() => {
      now = Date.now();
      void refresh();
    }, REFRESH_MS);
  });
  onDestroy(() => clearInterval(timer));

  /** The scope a parked run is kept under: the project the page shows. */
  function pageScope(): string {
    return load.status === 'ready' ? (load.data.project?.id ?? '') : '';
  }

  function refusalText(preview: RunPreview): string {
    const reason = preview.reason ?? '';
    return REFUSAL_TEXT[reason] ?? preview.message ?? 'This run cannot be sent here.';
  }

  // While a goal is named, the composer previews what the goal's map adds to the request as it is typed.
  $effect(() => {
    const typed = text;
    const intentId = goal?.intentId;
    if (!intentId || !typed.trim() || typed.length > 8_000) {
      goalFacts = null;
      return;
    }
    const timer = setTimeout(() => {
      previewRun(typed, randomId(), timeout, undefined, { intent_id: intentId })
        .then((preview) => {
          if (text === typed) goalFacts = preview.instruction ?? null;
        })
        .catch(() => {
          if (text === typed) goalFacts = null;
        });
    }, 400);
    return () => clearTimeout(timer);
  });

  async function start(event: SubmitEvent) {
    event.preventDefault();
    await send(false);
  }

  /**
   * Sends the composer's request. `omit` sends it without the goal's map, which the person chose after
   * the map was refused as too long. Without a goal, `omit` changes nothing.
   */
  async function send(omit: boolean) {
    if (!limits || textError || timeoutProblem || sending) return;
    const goalOption = goal ? { intent_id: goal.intentId, omit_instruction: omit } : undefined;
    const key = attempt && attempt.text === text && attempt.timeout === timeout ? attempt.key : randomId();
    attempt = { text, timeout, key };
    sending = true;
    notice = null;
    try {
      const preview = await previewRun(text, key, timeout, undefined, goalOption);
      if (!preview.available) {
        notice = { urgent: true, text: refusalText(preview) };
        return;
      }
      const parked: ParkedAssurance = {
        kind: 'run',
        scope: pageScope(),
        digest: preview.binding_digest ?? '',
        endpoint: '/api/runs/submit',
        body: { request: text, timeout_seconds: timeout, idempotency_key: key, ...goalFields(goalOption) },
        at: Date.now(),
      };
      if (preview.requires === 'approver') {
        const outcome = sendOutcome(await startRun(text, key, timeout, undefined, undefined, goalOption));
        attempt = null;
        text = '';
        notice = {
          urgent: false,
          text: outcome.kind === 'requested' ? 'Sent to an approver. It starts once an approver agrees to it.' : '',
        };
        await refresh();
        return;
      }
      const reply = await assureRun(
        (preview.level ?? 'confirm') as RunLevel,
        preview.binding_digest ?? '',
        preview.policy_version ?? '',
        preview.reauth_ready === true,
        parked,
        (assurance) =>
          startRun(text, key, timeout, undefined, preview.requires === 'nobody' ? undefined : assurance, goalOption),
      );
      if (!reply) return;
      clearParked();
      attempt = null;
      const outcome = sendOutcome(reply);
      if (outcome.kind === 'requested') {
        // The start policy changed under this person: it became a request, and nothing has started.
        text = '';
        notice = { urgent: false, text: requestedNotice(outcome.request) };
        await refresh();
        return;
      }
      navigate(href.run(outcome.session));
    } catch (error) {
      notice = {
        urgent: true,
        text: error instanceof ApiError ? errorCopy(error.code, error.message) : describeError(error),
      };
    } finally {
      sending = false;
    }
  }

  async function decide(request: RunRequestView, decision: 'approve' | 'reject') {
    const digest = request.digests?.[decision];
    if (deciding || !digest) return;
    deciding = request.id;
    notice = null;
    try {
      const parked: ParkedAssurance = {
        kind: 'run-decision',
        scope: request.id,
        digest,
        endpoint: '/api/runs/requests/decide',
        body: { id: request.id, decision, binding_digest: digest },
        at: Date.now(),
      };
      // The decision's own digest: an approval's digest cannot be sent as a rejection, or the reverse.
      // A decision is sent first; if the policy wants a fresh sign-in the server says so and the page parks it.
      const result = await assureRun(
        request.level ?? 'confirm',
        digest,
        request.policy_version,
        true,
        parked,
        (assurance) => decideRequest(request.id, decision, assurance),
      );
      if (result === undefined) return;
      notice = {
        urgent: false,
        text: decision === 'approve' ? 'Approved. The run is starting.' : 'Rejected. Nothing was started.',
      };
      await refresh();
    } catch (error) {
      notice = {
        urgent: true,
        text: error instanceof ApiError ? errorCopy(error.code, error.message) : describeError(error),
      };
    } finally {
      deciding = null;
    }
  }

  async function cancel(request: RunRequestView) {
    notice = null;
    try {
      await cancelRequest(request.id);
      notice = { urgent: false, text: 'Request cancelled. Nothing was started.' };
      await refresh();
    } catch (error) {
      notice = { urgent: true, text: error instanceof ApiError ? errorCopy(error.code, error.message) : describeError(error) };
    }
  }
</script>

<header class="head">
  <h1 tabindex="-1">Runs</h1>
</header>

{#if !goal}<RunnerActivity />{/if}

{#if load.status === 'loading'}
  <p class="muted" aria-busy="true">Reading runs…</p>
{:else if load.status === 'error'}
  <Alert urgent title="Runs could not be read">
    <p>{load.message}</p>
  </Alert>
{:else if !load.data.available}
  {@const info = unavailable(load.data.reason, load.data.message)}
  <EmptyState title={info.title}>
    {#if !goal && session.value?.runner_access}
      <p>To follow unattended work, open Project runner activity above. Journal access is separate from the agent service.</p>
    {/if}
    <p>{info.detail}</p>
  </EmptyState>
{:else}
  {@const data = load.data}
  <p class="service">
    {serviceSummary(data)}
    {#if data.service?.draining}<Chip label="Draining: no new runs" tone="act" />{/if}
    {#if busy}<Chip label="Busy: another run is active" tone="running" />{/if}
  </p>
  {#if data.policy && !data.policy.local}
    <p class="note" data-testid="run-policy-summary">Who may start runs: {data.policy.summary}
      {#if data.project}<a href={href.project(data.project.id)}>Open project policy</a>{/if}
    </p>
  {/if}

  {#if notice}
    <Alert urgent={notice.urgent} title={notice.urgent ? 'The run did not start' : 'Status'}>
      <p>{notice.text}</p>
    </Alert>
  {/if}

  {#if canStart}
    <section class="compose" aria-labelledby="start-heading">
      <h2 id="start-heading">Start a run</h2>
      {#if goal}
        <p class="note" data-testid="run-goal">
          For goal <a href={href.goal(goal.projectId, goal.intentId)}><code>{goal.intentId}</code></a>. Its confirmed
          instruction map is sent with the request.
        </p>
      {/if}
      <form onsubmit={start}>
        <label for="run-request">What should the agent do?</label>
        <textarea id="run-request" rows="4" bind:value={text} aria-describedby="run-request-help"></textarea>
        <p id="run-request-help" class="help" class:problem={textError !== null && text.length > 0}>
          {#if textError && text.length > 0}{textError}{:else}Up to {data.limits?.request_max.toLocaleString()} characters.{/if}
        </p>
        {#if goal}
          <RunInstructionNote facts={goalFacts} {sending} onsendwithout={() => send(true)} />
        {/if}
        <div class="options">
          <p class="note">Inference for new runs: <strong>{modelSelection(data.service?.inference)}</strong></p>
          <label class="timeout">
            Time limit (seconds)
            <input type="number" min="1" max={data.limits?.timeout_max_s} step="1" bind:value={timeout} aria-describedby="run-timeout-help" />
          </label>
          <p id="run-timeout-help" class="help" class:problem={timeoutProblem !== null}>
            {timeoutProblem ?? `The run stops after ${timeoutText(timeout)}.`}
          </p>
        </div>
        <p class="note">
          {#if sendsForApproval}
            Your request waits for an approver. Nothing starts until one agrees, and you can cancel it meanwhile.
          {:else}
            A run spends model time and its workers edit this project's checkout, as the owner would from the terminal.
            Nothing asks an approver first; follow it here and cancel it if it goes wrong.
          {/if}
        </p>
        <button type="submit" class="button" data-variant="primary" disabled={!!textError || !!timeoutProblem || sending}>
          {sending ? 'Sending…' : sendLabel}
        </button>
      </form>
    </section>
  {:else if data.role === 'viewer'}
    <p class="note">You can see whether the service is busy. Runs are listed for contributors and above, and for owners.</p>
  {/if}

  {#if waiting.length}
    <section aria-labelledby="waiting-heading">
      <h2 id="waiting-heading">Waiting for your decision</h2>
      <ul class="list" aria-label="Run requests waiting for a decision">
        {#each waiting as request (request.id)}
          <li class="request">
            <p class="request-meta">
              {request.requester.label} <span class="muted">(#{request.requester.short_id})</span> ·
              asked {updatedText(request.created_at, now)}
            </p>
            <p class="request-text">{markHiddenCharacters(request.text)}</p>
            {#if request.hidden_characters || hasHiddenCharacters(request.text)}
              <p class="problem" role="note">
                This request has hidden or reordering characters, shown in brackets above. Read it closely before you approve.
              </p>
            {/if}
            <dl class="request-facts">
              <dt>Time limit</dt>
              <dd>{timeoutText(request.timeout_seconds)}</dd>
              <dt>Model selection at request</dt>
              <dd>{modelSelection(request.inference)}</dd>
              <dt>Runs</dt>
              <dd>
                {#if request.target.kind === 'new' || !request.target.run}
                  A new run
                {:else if request.target.owner_session}
                  Continues an owner session (started in the terminal) · run {request.target.run.slice(0, 8)}
                {:else}
                  Continues the run started by {request.target.started_by ?? 'someone else'} · run {request.target.run.slice(0, 8)}
                {/if}
              </dd>
              <dt>Level</dt>
              <dd>{LEVEL_LABELS[(request.level ?? 'confirm') as keyof typeof LEVEL_LABELS]}</dd>
            </dl>
            {#if request.policy_current === false}
              <p class="help">Set under an earlier policy. Approving uses the current policy, so check the level above.</p>
            {/if}
            <div class="actions">
              <button
                type="button"
                class="button"
                data-variant="primary"
                disabled={deciding !== null || !request.digests}
                aria-label="Approve: {request.requester.label}'s request"
                onclick={() => decide(request, 'approve')}>Approve</button
              >
              <button
                type="button"
                class="button"
                data-variant="quiet"
                disabled={deciding !== null || !request.digests}
                aria-label="Reject: {request.requester.label}'s request"
                onclick={() => decide(request, 'reject')}>Reject</button
              >
            </div>
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if mine.length}
    <section aria-labelledby="mine-heading">
      <h2 id="mine-heading">Your requests</h2>
      <ul class="list">
        {#each mine as request (request.id)}
          <li class="request">
            <p class="request-text">{request.text}</p>
            <p class="request-meta">
              <Chip label={REQUEST_STATUS_LABELS[request.status]} tone={requestTone(request.status)} />
              {#if request.run_session}· <a href={href.run(request.run_session)}>Open the run</a>{/if}
            </p>
            {#if request.can_cancel}
              <div class="actions">
                <button
                  type="button"
                  class="button"
                  data-variant="quiet"
                  aria-label="Cancel request: {request.text.slice(0, 60)}"
                  onclick={() => cancel(request)}>Cancel request</button
                >
              </div>
            {/if}
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  <h2 class="list-heading">Runs</h2>
  {#if data.runs.length}
    <ul class="list">
      {#each data.runs as run (run.session)}
        <Row
          title={run.title || 'Untitled run'}
          href={href.run(run.session)}
          level={run.state === 'failed' || run.state === 'interrupted' ? 'act' : 'aware'}
        >
          {#snippet meta()}
            <span>
              {run.owner_session
                ? run.owner_known === false
                  ? 'Owner of this run unknown — older than the run history'
                  : 'Owner session'
                : run.mine
                  ? 'Started by you'
                  : `Started by ${run.started_by}`}
              · {updatedText(run.updated_at, now)}
            </span>
          {/snippet}
          {#snippet status()}
            <Chip label={stateLabel(run.state)} tone={stateTone(run.state)} />
          {/snippet}
        </Row>
      {/each}
    </ul>
    {#if data.runs_truncated}
      <p class="muted">Showing the newest {data.runs.length} runs.</p>
    {/if}
  {:else}
    <EmptyState title="No runs yet">
      <p>{canStart ? 'Start one above. Its output appears here while it runs.' : 'Runs you can see will be listed here.'}</p>
    </EmptyState>
  {/if}
{/if}

<style>
  .head {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: var(--space-3);
  }

  .service {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    align-items: center;
    color: var(--color-text-muted);
  }

  .compose {
    margin-top: var(--space-4);
    display: grid;
    gap: var(--space-2);
    max-width: 44rem;
  }

  h2 {
    font-size: var(--text-lg);
    margin: var(--space-4) 0 var(--space-1);
  }

  form {
    display: grid;
    gap: var(--space-2);
  }

  label {
    font-weight: 600;
  }

  textarea,
  input {
    font: inherit;
    padding: var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    color: var(--color-text);
  }

  .options {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2) var(--space-4);
    align-items: flex-start;
  }

  .timeout input {
    display: block;
    width: 9rem;
    margin-top: var(--space-1);
    font-weight: 400;
  }

  .help,
  .note,
  .muted {
    margin: 0;
    font-size: var(--text-sm);
    color: var(--color-text-muted);
  }

  .problem {
    color: var(--color-danger);
  }

  .request {
    display: grid;
    gap: var(--space-1);
    padding: var(--space-3);
    border-bottom: 1px solid var(--color-border);
  }

  .request p {
    margin: 0;
  }

  .request-text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .request-meta {
    font-size: var(--text-sm);
    color: var(--color-text-muted);
  }

  .request-facts {
    display: grid;
    grid-template-columns: max-content 1fr;
    gap: var(--space-1) var(--space-3);
    margin: 0;
    font-size: var(--text-sm);
  }

  .request-facts dt {
    color: var(--color-text-muted);
  }

  .request-facts dd {
    margin: 0;
    overflow-wrap: anywhere;
  }

  .actions {
    display: flex;
    gap: var(--space-2);
    flex-wrap: wrap;
  }

  .list-heading {
    margin-top: var(--space-5);
  }

  .list {
    margin: var(--space-2) 0 0;
    padding: 0;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    overflow: hidden;
    list-style: none;
  }
</style>
