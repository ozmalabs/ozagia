<script lang="ts">
  import { onDestroy, onMount, tick } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import Chip from '../components/Chip.svelte';
  import EmptyState from '../components/EmptyState.svelte';
  import { ApiError, describeError, randomId } from '../lib/api';
  import { absoluteTime } from '../lib/format';
  import { clearParked, parkedFor, type ParkedAssurance } from '../lib/assurance';
  import { href } from '../lib/routes';
  import { assureRun } from '../lib/run-assure';
  import { cancelRun, previewRun, startRun } from '../lib/run-api';
  import { watchRun, type Connection } from '../lib/run-stream';
  import RunActivityGraph from '../components/RunActivityGraph.svelte';
  import { readRunTimeout } from '../lib/run-preferences';
  import { modelSelection } from '../lib/runs';
  import { REQUEST_STATUS_LABELS, endCopy, ownerText, requestedNotice, sendOutcome } from '../lib/run-copy';
  import {
    FOLLOW_UP_TIMEOUT_MAX_S,
    agentLine,
    coordinatorLine,
    errorCopy,
    requestError,
    sendBlockedBy,
    shortHash,
    stateLabel,
    stateTone,
    timeoutError,
    timeoutText,
    totalsLine,
  } from '../lib/runs';
  import type { RunLevel, RunRequestView, RunView } from '../lib/types';

  let { session }: { session: string } = $props();

  type Load =
    | { status: 'loading' }
    | { status: 'ready'; view: RunView }
    | { status: 'error'; message: string; code: string };

  let load = $state<Load>({ status: 'loading' });
  let connection = $state<Connection | 'ended'>('polling');
  let endReason = $state<{ reason: string; state?: string } | null>(null);
  let restart: ReturnType<typeof setTimeout> | undefined;
  let tab = $state<'project' | 'agents'>('project');
  const TABS = ['project', 'agents'] as const;

  /** WAI-ARIA tabs: Left and Right move between tabs (wrapping), Home and End go to the ends. */
  function onTabKeydown(event: KeyboardEvent) {
    const index = TABS.indexOf(tab);
    let next: number;
    if (event.key === 'ArrowRight') next = (index + 1) % TABS.length;
    else if (event.key === 'ArrowLeft') next = (index - 1 + TABS.length) % TABS.length;
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = TABS.length - 1;
    else return;
    event.preventDefault();
    tab = TABS[next];
    tick().then(() => document.getElementById(`tab-${tab}`)?.focus());
  }
  let sendText = $state('');
  let timeout = $state(readRunTimeout());
  let sending = $state(false);
  let stopping = $state(false);
  let notice = $state<{ urgent: boolean; title: string; text: string } | null>(null);
  // A follow-up an approver must decide first. It is shown as a request, never as a turn in this run.
  let requested = $state<RunRequestView | null>(null);
  let attempt = $state<{ text: string; timeout: number; key: string } | null>(null);
  let stop: (() => void) | undefined;

  const view = $derived(load.status === 'ready' ? load.view : null);
  const title = $derived(
    view ? (view.messages.find((message) => message.role === 'You')?.text ?? 'Run') : 'Run',
  );
  const sendProblem = $derived(view ? requestError(sendText, 8000) : null);
  const timeoutProblem = $derived(timeoutError(timeout, FOLLOW_UP_TIMEOUT_MAX_S));
  const sendOff = $derived(
    !view || !view.controls.continue || sending || view.state === 'running' || !!timeoutProblem,
  );
  const cancelShown = $derived(!!view && view.controls.cancel);
  const liveText = $derived(
    connection === 'live'
      ? 'Live'
      : connection === 'ended' && endReason
        ? endCopy(endReason.reason, endReason.state)
        : connection === 'reconnecting'
          ? 'Reconnecting…'
          : 'Checking for updates…',
  );

  function begin() {
    stop?.();
    clearTimeout(restart);
    connection = 'polling';
    endReason = null;
    stop = watchRun(session, {
      snapshot(next) {
        load = { status: 'ready', view: next };
        if (next.state !== 'running') stopping = false;
      },
      ended(reason, state) {
        endReason = { reason, state };
        if (reason === 'server_stopping') {
          // The console is restarting: watch again once it is back, rather than ending the page.
          connection = 'reconnecting';
          restart = setTimeout(begin, 5000);
          return;
        }
        connection = 'ended';
      },
      connection(next) {
        if (connection !== 'ended') connection = next;
      },
      failed(error) {
        stopping = false;
        load = {
          status: 'error',
          code: error instanceof ApiError ? error.code : 'error',
          message: error instanceof ApiError ? errorCopy(error.code, error.message) : describeError(error),
        };
      },
    });
  }

  onMount(() => {
    begin();
    // A follow-up parked for a sign-in comes back into the composer, one click from being sent.
    const parked = parkedFor('run', session);
    if (parked) {
      sendText = String(parked.body.request ?? '');
      timeout = Number(parked.body.timeout_seconds ?? timeout);
      attempt = { text: sendText, timeout, key: String(parked.body.idempotency_key ?? randomId()) };
      notice = { urgent: false, title: 'Signed in again', text: 'Choose Send to send the follow-up.' };
    }
  });
  onDestroy(() => {
    stop?.();
    clearTimeout(restart);
  });

  /**
   * A follow-up is previewed and assured the same way as a new start (see Runs). An approver
   * policy turns it into a request, which this page shows; the run itself is not continued.
   */
  async function send(event: SubmitEvent) {
    event.preventDefault();
    if (sendOff || sendProblem) return;
    const key = attempt && attempt.text === sendText && attempt.timeout === timeout ? attempt.key : randomId();
    attempt = { text: sendText, timeout, key };
    sending = true;
    notice = null;
    try {
      const preview = await previewRun(sendText, key, timeout, session);
      if (!preview.available) {
        notice = { urgent: true, title: 'Not sent', text: preview.message ?? 'This follow-up cannot be sent here.' };
        return;
      }
      if (preview.requires === 'approver') {
        return showRequested(await startRun(sendText, key, timeout, session));
      }
      const parked: ParkedAssurance = {
        kind: 'run',
        scope: session,
        digest: preview.binding_digest ?? '',
        endpoint: '/api/runs/submit',
        body: { request: sendText, timeout_seconds: timeout, idempotency_key: key, session },
        at: Date.now(),
      };
      const reply = await assureRun(
        (preview.level ?? 'confirm') as RunLevel,
        preview.binding_digest ?? '',
        preview.policy_version ?? '',
        preview.reauth_ready === true,
        parked,
        (assurance) =>
          startRun(sendText, key, timeout, session, preview.requires === 'nobody' ? undefined : assurance),
      );
      if (!reply) return;
      clearParked();
      showRequested(reply);
    } catch (error) {
      notice = {
        urgent: true,
        title: 'Not sent',
        text: error instanceof ApiError ? errorCopy(error.code, error.message) : describeError(error),
      };
    } finally {
      sending = false;
    }
  }

  /** The outcome of a sent follow-up: a request for an approver, or a turn that the run took. */
  function showRequested(reply: Parameters<typeof sendOutcome>[0]) {
    const outcome = sendOutcome(reply);
    attempt = null;
    if (outcome.kind === 'requested') {
      requested = outcome.request;
      sendText = '';
      notice = { urgent: false, title: 'Sent for approval', text: requestedNotice(outcome.request) };
      return;
    }
    requested = null;
    sendText = '';
    notice = outcome.replayed
      ? { urgent: false, title: 'Already sent', text: 'This follow-up was sent earlier, so it was not sent again.' }
      : null;
    begin();
  }

  async function cancel() {
    notice = null;
    try {
      await cancelRun(session);
      stopping = true;
      begin();
    } catch (error) {
      notice = {
        urgent: true,
        title: 'Not sent',
        text: error instanceof ApiError ? errorCopy(error.code, error.message) : describeError(error),
      };
    }
  }
</script>

<header class="head">
  <h1 tabindex="-1">{load.status === 'error' ? 'Run' : title}</h1>
  {#if view}<Chip label={stateLabel(view.state)} tone={stateTone(view.state)} />{/if}
</header>

{#if load.status === 'loading'}
  <p class="muted" aria-busy="true">Reading this run…</p>
{:else if load.status === 'error'}
  {#if load.code === 'agent_service_not_connected'}
    <EmptyState title="No agent service is connected to this console">
      <p>Runs use the owner’s agent service. Open this page once the service is connected.</p>
    </EmptyState>
  {:else if load.code === 'run_not_found'}
    <EmptyState title="No such run">
      <p>It may have been removed. <a href={href.runs()}>Back to Runs</a></p>
    </EmptyState>
  {:else}
    <Alert urgent title={load.code === 'run_not_visible' ? 'This run is not visible to you' : 'This run could not be read'}>
      <p>{load.message} <a href={href.runs()}>Back to Runs</a></p>
    </Alert>
  {/if}
{:else if view}
  <p class="context">
    {#if view.goal}Goal: {view.goal.label}{:else}Goal: None set{/if}
    · Project {view.project.name}
    · {#if view.owner_session}{ownerText(view)}{:else if view.started_by?.mine}Started by you{:else}Started by {view.started_by?.label}{/if}
  </p>
  <p class="live" aria-live="polite">{liveText}{#if stopping} · Stopping…{/if}</p>

  {#if notice}
    <Alert urgent={notice.urgent} title={notice.title}>
      <p>{notice.text}</p>
    </Alert>
  {/if}

  <section class="panel" aria-labelledby="status-heading">
    <h2 id="status-heading">Status</h2>
    <p class="line strong">{coordinatorLine(view)}</p>
    {#if view.state === 'running' && view.status.phase}<p>{view.status.phase}</p>{/if}
    {#if view.status.active_agent}
      <p class="line">{agentLine(view.status.active_agent)}</p>
      <p class="muted">{view.status.active_agent.title} — {view.status.active_agent.detail}</p>
    {:else if view.agents.length}
      <p class="muted">{totalsLine(view.status.totals)}</p>
    {/if}
    {#if cancelShown}
      <p><button type="button" class="button" onclick={cancel} disabled={stopping}>Cancel run</button></p>
    {/if}
  </section>

  <RunActivityGraph {view} connected={!stopping && (connection === 'live' || connection === 'polling')} />

  <details class="plan">
    <summary>PLAN · {view.plan?.goal ?? 'No plan yet'}</summary>
    {#if view.plan}
      {#if view.plan.boundary}<p class="blocked">Blocked: {view.plan.boundary}</p>{/if}
      <ol class="assignments">
        {#each view.plan.workers as worker, index (index)}
          <li><strong>{worker.title}</strong><br /><span class="muted">{worker.task}</span></li>
        {/each}
        {#if view.plan.follow_up}
          <li><strong>Follow-up: {view.plan.follow_up.title}</strong><br /><span class="muted">{view.plan.follow_up.task}</span></li>
        {/if}
      </ol>
    {:else}
      <p class="muted">The coordinator has not planned this run yet.</p>
    {/if}
  </details>

  <section class="worklog" aria-labelledby="worklog-heading">
    <h2 id="worklog-heading">Worklog</h2>
    <div class="tabs" role="tablist" aria-label="Worklog">
      <button
        type="button"
        role="tab"
        id="tab-project"
        aria-selected={tab === 'project'}
        aria-controls="panel-project"
        tabindex={tab === 'project' ? 0 : -1}
        onclick={() => (tab = 'project')}
        onkeydown={onTabKeydown}>Project</button
      >
      <button
        type="button"
        role="tab"
        id="tab-agents"
        aria-selected={tab === 'agents'}
        aria-controls="panel-agents"
        tabindex={tab === 'agents' ? 0 : -1}
        onclick={() => (tab = 'agents')}
        onkeydown={onTabKeydown}>Agents</button
      >
    </div>

    {#if tab === 'project'}
      <div role="tabpanel" id="panel-project" aria-labelledby="tab-project">
        {#if view.project_status}<p class="muted">Project status: {view.project_status}</p>{/if}
        {#if view.messages.length}
          <div role="log" aria-label="Project worklog">
            <ol class="messages">
              {#each view.messages as message, index (index)}
                <li>
                  <p class="role">{message.role}</p>
                  <p class="text">{message.text}</p>
                </li>
              {/each}
            </ol>
          </div>
        {:else}
          <p class="muted">Nothing has been logged yet.</p>
        {/if}
      </div>
    {:else}
      <div role="tabpanel" id="panel-agents" aria-labelledby="tab-agents">
        {#if view.agents.length}
          <ul class="agents">
            {#each view.agents as agent (agent.id)}
              <li>
                <p><strong>{agent.title}</strong> · {agent.status}</p>
                <p class="muted">{agent.role}</p>
                <p class="muted">{agent.calls} calls · {agent.edits} edits{agent.detail ? ` · ${agent.detail}` : ''}</p>
                {#each agent.changes as change, index (index)}
                  <p class="muted">Edit reported: {change}</p>
                {/each}
              </li>
            {/each}
          </ul>
        {:else}
          <p class="muted">No agent activity yet.</p>
        {/if}
      </div>
    {/if}
  </section>

  {#if view.turns.length}
    <section class="requests" aria-labelledby="requests-heading">
      <h2 id="requests-heading">Requests</h2>
      <ul>
        {#each view.turns as turn, index (index)}
          <li>
            {turn.mine ? 'You sent' : `Sent by ${turn.by}, not you:`} {turn.length} characters at {absoluteTime(turn.at)}{turn.approved_by
              ? `, approved by ${turn.approved_by}`
              : ''} ·
            <code title={turn.sha256}>{shortHash(turn.sha256)}</code>
            · Model selection: {modelSelection(turn.inference)}
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  {#if requested}
    <section class="requests" aria-labelledby="pending-heading">
      <h2 id="pending-heading">Waiting for an approver</h2>
      <p class="request-meta">
        {REQUEST_STATUS_LABELS[requested.status]} · sent {absoluteTime(requested.created_at)} · time limit {timeoutText(requested.timeout_seconds)}
      </p>
    </section>
  {/if}

  <section class="send" aria-labelledby="send-heading">
    <h2 id="send-heading">Send to this run</h2>
    {#if view.controls.continue}
      <form onsubmit={send}>
        <p>Inference for this follow-up: <strong>{modelSelection(view.inference)}</strong></p>
        <label for="run-send">Message</label>
        <textarea id="run-send" rows="3" bind:value={sendText} disabled={sending}></textarea>
        <p class="help" class:problem={!!sendProblem && sendText.length > 0}>{sendProblem ?? 'Sent as a new request in this run.'}</p>
        <label for="run-send-timeout">Time limit (seconds)</label>
        <input id="run-send-timeout" type="number" min="1" max={FOLLOW_UP_TIMEOUT_MAX_S} step="1" bind:value={timeout} disabled={sending} />
        <p class="help" class:problem={!!timeoutProblem}>{timeoutProblem ?? `The run stops after ${timeoutText(timeout)}.`}</p>
        <button type="submit" class="button" data-variant="primary" disabled={sendOff || !!sendProblem}>
          {sending ? 'Sending…' : 'Send'}
        </button>
      </form>
    {:else}
      <p class="muted">{sendBlockedBy(view) || 'Sending is not available for this run.'}</p>
    {/if}
  </section>
{/if}

<style>
  .head {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    flex-wrap: wrap;
  }

  .context,
  .live,
  .muted,
  .help {
    margin: var(--space-1) 0;
    font-size: var(--text-sm);
    color: var(--color-text-muted);
  }

  .panel,
  .worklog,
  .requests,
  .send,
  .plan {
    margin-top: var(--space-4);
    display: grid;
    gap: var(--space-2);
  }

  h2 {
    font-size: var(--text-lg);
    margin: 0;
  }

  .line {
    margin: 0;
  }

  .strong {
    font-weight: 600;
  }

  .blocked {
    font-weight: 600;
  }

  .assignments,
  .messages,
  .agents,
  .requests ul {
    margin: 0;
    padding-left: var(--space-4);
    display: grid;
    gap: var(--space-2);
  }

  .messages {
    list-style: none;
    padding-left: 0;
  }

  .messages .role {
    margin: 0;
    font-size: var(--text-xs);
    font-weight: 700;
    letter-spacing: 0.04em;
    color: var(--color-text-muted);
  }

  .messages .text {
    margin: 0;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }

  .agents {
    list-style: none;
    padding-left: 0;
  }

  .tabs {
    display: flex;
    gap: var(--space-2);
  }

  .tabs [role='tab'] {
    font: inherit;
    padding: var(--space-1) var(--space-3);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    background: transparent;
    color: var(--color-text-muted);
    cursor: pointer;
  }

  .tabs [role='tab'][aria-selected='true'] {
    color: var(--color-text);
    background: var(--color-surface-raised);
    font-weight: 600;
  }

  [role='tabpanel'] {
    display: grid;
    gap: var(--space-2);
  }

  code {
    font-family: var(--font-mono, ui-monospace, monospace);
  }

  form {
    display: grid;
    gap: var(--space-2);
    max-width: 44rem;
  }

  textarea {
    font: inherit;
    padding: var(--space-2);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    background: var(--color-surface);
    color: var(--color-text);
  }

  .problem {
    color: var(--color-danger);
  }
</style>
