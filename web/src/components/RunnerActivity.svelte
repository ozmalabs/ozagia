<script lang="ts">
  import Alert from './Alert.svelte';
  import Chip from './Chip.svelte';
  import Row from './Row.svelte';
  import { ApiError, describeError, getJson } from '../lib/api';
  import { href } from '../lib/routes';
  import { session } from '../lib/session.svelte';

  type Attempt = {
    work_id?: string; started_at?: number | null;
    attempt_id: string; title: string; phase: string; finished_at: number | null;
    detail: string | null; timing: Record<string, number | null>;
  };
  type Activity = {
    controller: string;
    runs: { intent_id: string; title: string; paused: boolean; last_status: string | null;
      last_status_at?: number | null; authorized_at?: number; authorized_tasks?: number | null;
      objective_changed?: boolean;
      admission_window?: { starts_at_ms: number; ends_at_ms: number; observed_at_ms?: number; fresh_until_ms?: number } | null;
      inference_slots?: number | null; verifier_slots?: number | null;
      approval_scope_known?: boolean; intent_state?: string;
      work: { work_id: string; title: string; state: string; blocked_by: string[]; prerequisites?: string }[];
      attempts: Attempt[]; work_omitted: number; attempts_omitted: number }[];
    runs_omitted: number;
    outcomes_attempts: { intent_id: string; intent_title: string; attempt_id: string; title: string;
      state: string; outcome: string | null; detail: string | null; revision_current: boolean }[];
    outcomes_attempts_omitted: number;
  };

  let projects = $state<{ id: string; name: string }[]>([]);
  let project = $state('');
  let activity = $state<Activity | null>(null);
  let projectsError = $state('');
  let readingProjects = $state(false);
  let activityError = $state('');
  let readAt = $state<number | null>(null);
  const stamp = (ms: number) => new Date(ms).toLocaleString(undefined, {
    dateStyle: 'medium', timeStyle: 'medium',
  });
  let expanded = $state(false);
  let reload = $state(0);
  const authorized = $derived(!!session.value && (session.value.runner_access ??
    (session.value.signed_in && (session.value.mode !== 'oidc' || session.value.system))));
  const timings = [
    ['inference_slot_ms', 'Inference'], ['verification_wait_ms', 'Verifier queue'],
    ['verification_ms', 'Verification'], ['task_elapsed_ms', 'Total'],
  ];
  const reviewStates = new Set(['failed', 'cancelled', 'waiting', 'stale']);
  type Run = Activity['runs'][number];
  type Work = Run['work'][number];
  function reason(item: Work) {
    switch (item.prerequisites) {
      case 'claimed': return 'An attempt is already queued or running. Inspect it before retrying.';
      case 'scope': return 'Project scope unclear. Check the project link.';
      case 'revision': return 'Earlier revision. Check the current goal.';
      case 'milestone': return `Milestone for review, outside the task list.${item.blocked_by.length ? ` Needs ${item.blocked_by.join(', ')}.` : ''}`;
      case 'decision': return 'A workflow decision is required.';
      case 'branch': return 'The workflow has not selected this path.';
      case 'dependencies': return item.blocked_by.length ? `Needs ${item.blocked_by.join(', ')}` : 'Workflow prerequisites are incomplete.';
      case 'state': return `${item.state} · Inspect work details.`;
      default: return 'Prerequisites unknown. Check the journal.';
    }
  }

  function guidance(run: Run, read: number, controller: string) {
    if (run.objective_changed) return 'Approval predates this goal. Compare the approved scope with the current revision.';
    if (!run.approval_scope_known) return 'Approval evidence incomplete. Check the approved task list and policy on the runner host.';
    if (run.paused) return 'Pause recorded. Check the runner host before considering any new work.';
    if (run.last_status?.startsWith('blocked')) return 'Runner reported a block. Review the last status and the affected work.';
    if (run.work.some(item => reviewStates.has(item.state))) return 'Work needs review. Inspect the affected task and its earlier attempts.';
    if (run.last_status === 'complete') return 'Completion recorded. Inspect the result before planning more work.';
    if (!['accepted', 'running'].includes(run.intent_state ?? '')) return 'No active goal confirmed. Inspect the goal state.';
    if (run.work.some(item => !item.prerequisites)) return 'Dependency evidence missing. Check the current journal.';
    if (run.work_omitted || run.attempts_omitted) return 'Partial report. Check the full goal history for other holds.';
    const window = run.admission_window;
    if (!window) return 'Quota window unknown. Check the approved policy on the runner host.';
    if (window.ends_at_ms <= read) return 'Recorded window ended. Check for a current approval on the runner host.';
    if (window.starts_at_ms > read) return 'Recorded window has not started. Check the scheduled start.';
    if (window.observed_at_ms == null || window.fresh_until_ms == null) return 'Quota reading time unknown. Check remaining quota on the runner host.';
    if (window.observed_at_ms > read || window.fresh_until_ms < read) return 'Quota reading is stale or clocks disagree. Check for a fresh reading on the runner host.';
    if (controller !== 'lock held') return 'Controller unconfirmed. Check the runner host.';
    return 'Check the runner host for remaining quota and admission checks. A recorded window alone cannot confirm capacity.';
  }
  let change = $state('');

  function priority(run: Run) {
    if (run.attempts.some(attempt => attempt.finished_at == null)) return 0;
    if (run.paused || run.last_status?.startsWith('blocked') || run.work.some(item => reviewStates.has(item.state))) return 1;
    return run.last_status === 'complete' ? 3 : 2;
  }

  function observedChanges(previous: Activity, next: Activity) {
    const updates: string[] = [];
    for (const run of next.runs) {
      const old = previous.runs.find(row => row.intent_id === run.intent_id);
      if (!old) {
        updates.push(`${run.title}: newly observed`);
        continue;
      }
      const changes: string[] = [];
      if (run.paused !== old.paused) changes.push(run.paused ? 'pause recorded' : 'pause cleared');
      if (run.last_status && run.last_status !== old.last_status) changes.push(run.last_status);
      for (const item of run.work) {
        const prior = old.work.find(row => row.work_id === item.work_id);
        if (prior?.state !== item.state) changes.push(`${item.title}: ${item.state}`);
      }
      for (const attempt of run.attempts) {
        const prior = old.attempts.find(row => row.attempt_id === attempt.attempt_id);
        if (attempt.finished_at == null && prior?.phase !== attempt.phase) changes.push(`${attempt.title}: ${attempt.phase}`);
      }
      if (changes.length) updates.push(`${run.title} — ${changes.slice(0, 3).join('; ')}${changes.length > 3 ? `; +${changes.length - 3} more` : ''}`);
    }
    return updates.join(' · ');
  }

  $effect(() => {
    void reload;
    if (!authorized || !expanded) {
      projects = [];
      project = '';
      return;
    }
    const request = new AbortController();
    projectsError = '';
    readingProjects = true;
    getJson<{ projects: typeof projects }>('/api/runner-activity', undefined, request.signal).then((result) => {
      if (request.signal.aborted) return;
      projects = result.projects;
      if (!projects.some((entry) => entry.id === project)) project = projects[0]?.id ?? '';
    }).catch((error) => {
      if (!request.signal.aborted) projectsError = describeError(error);
    }).finally(() => {
      if (!request.signal.aborted) readingProjects = false;
    });
    return () => request.abort();
  });

  $effect(() => {
    const selected = project;
    activity = null;
    change = '';
    readAt = null;
    activityError = '';
    if (!authorized || !expanded || !selected) return;
    const request = new AbortController();
    let timer: ReturnType<typeof setTimeout>;

    async function refresh() {
      try {
        if (!document.hidden) {
          const signal = AbortSignal.any([request.signal, AbortSignal.timeout(15000)]);
          const next = await getJson<Activity>('/api/runner-activity', { project_id: selected }, signal);
          if (!request.signal.aborted) {
            // Keep existing cards in place while someone is reading or using the keyboard.
            if (activity) {
              const order = activity.runs.map(run => run.intent_id);
              next.runs.sort((a, b) => order.indexOf(a.intent_id) - order.indexOf(b.intent_id));
              const updates = observedChanges(activity, next);
              if (updates) change = `Last change seen ${stamp(Date.now())} · ${updates}`;
              else if (order.some(id => !next.runs.some(run => run.intent_id === id))) change = '';
            } else {
              next.runs.sort((a, b) => priority(a) - priority(b));
            }
            activity = next;
            readAt = Date.now();
            activityError = '';
          }
        }
      } catch (error) {
        if (!request.signal.aborted) {
          if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
            activity = null;
            change = '';
            readAt = null;
          }
          activityError = describeError(error);
        }
      } finally {
        if (!request.signal.aborted) timer = setTimeout(refresh, 5000);
      }
    }

    void refresh();
    function checkAge() {
      if (readAt && Date.now() - readAt > 20000) activityError = 'Waiting for a fresh journal read.';
    }
    document.addEventListener('visibilitychange', checkAge);
    return () => {
      document.removeEventListener('visibilitychange', checkAge);
      request.abort();
      clearTimeout(timer);
    };
  });
</script>

{#if authorized}
  <details class="activity" bind:open={expanded}>
    <summary><span>Project runner activity</span> <small>· Unattended work</small></summary>
    {#if projectsError}
      <Alert urgent title="Could not list runner projects"><p>{projectsError}</p></Alert>
      <button type="button" class="button" onclick={() => reload++}>Try again</button>
    {:else if readingProjects && !projects.length}
      <p role="status">Reading runner projects…</p>
    {:else if projects.length}
      <div class="line">
        <label for="runner-project">Project journal</label>
        <select id="runner-project" bind:value={project}>
          {#each projects as entry}<option value={entry.id}>{entry.name}</option>{/each}
        </select>
        {#if readAt}<small>Last read {stamp(readAt)}</small>{/if}
      </div>
    {:else}
      <p>No runner project journals are available yet.</p>
    {/if}

    {#if activityError}
      <Alert urgent title={activity ? 'Updates unavailable; showing the last report' : 'Runner activity unavailable'}>
        <p>{activityError}</p>
      </Alert>
    {:else if project && !activity}
      <p role="status">Reading the project journal…</p>
    {/if}

    {#if activity}
      <div role="status" aria-atomic="true" class="changes">{change}</div>
      <p class="muted">{activity.controller === 'not observable from this server'
        ? 'This server cannot observe the runner process.'
        : `Runner controller: ${activity.controller}.`} Journal entries can outlast the process.</p>
      {#if !activity.runs.length && !activity.outcomes_attempts.length}
        <p>No runner or Outcomes attempts have been recorded for this project.</p>
      {/if}
      {#each activity.runs as run (run.intent_id)}
        {@const current = run.attempts.filter((attempt) => attempt.finished_at == null)}
        {@const earlier = run.attempts.filter((attempt) => attempt.finished_at != null)}
        {@const latest = earlier.sort((a, b) => (b.finished_at ?? 0) - (a.finished_at ?? 0))[0]}
        {@const done = run.work.filter((item) => item.state === 'completed').length}
        {@const milestones = run.work.filter((item) => item.prerequisites === 'milestone').length}
        {@const review = run.work.filter((item) => reviewStates.has(item.state))}
        {@const waiting = run.work.filter((item) => !reviewStates.has(item.state) && item.state !== 'completed' && (item.blocked_by.length || item.state === 'blocked'))}
        {@const blocked = run.last_status?.startsWith('blocked')}
        {@const known = run.approval_scope_known && !run.objective_changed && run.work.every(item => item.prerequisites)}
        {@const candidates = run.work.filter(item => item.state === 'queued' && item.prerequisites === 'clear')}
        {@const held = run.work.filter(item => item.state !== 'completed' && item.prerequisites !== 'clear')}
        <section class="run" aria-label={run.title}>
          <div class="line">
            <h2>{run.title}</h2>
            {#if activityError}<Chip label="Stale report" tone="act" />
            {:else if run.paused}<Chip label="Pause recorded" tone="act" />
            {:else if blocked}<Chip label="Blocked" tone="act" />
            {:else if review.length}<Chip label="Needs review" tone="act" />
            {:else if current.length}<Chip label="Unfinished" tone="neutral" />
            {:else if run.last_status === 'complete'}<Chip label="Complete" tone="ok" />{/if}
          </div>
          {#if run.objective_changed}<p class="warning">The objective changed after approval. Check the scope before continuing.</p>{/if}
          <p class="muted">{run.authorized_tasks == null ? 'Approved scope unavailable' : `${run.authorized_tasks} approved ${run.authorized_tasks === 1 ? 'task' : 'tasks'}`}
            {#if run.authorized_at} · Approved {stamp(run.authorized_at)}{/if}
            {#if run.admission_window}
              <br />Admission window · {stamp(run.admission_window.starts_at_ms)} – {stamp(run.admission_window.ends_at_ms)}
              {#if readAt && run.admission_window.ends_at_ms <= readAt} · Ended at last read{/if}
            {:else} · Time limit unavailable{/if}</p>
          {#if run.last_status}
            <p class:warning={blocked}>Last status{#if run.last_status_at} · {stamp(run.last_status_at)}{/if} · {run.last_status}</p>
          {:else if !run.paused}
            <p class="muted">No runner status reported.</p>
          {/if}
          {#if current.length && activity.controller !== 'lock held'}
            <p class="warning">No confirmed controller. Check the runner host to see whether work is still progressing.</p>
          {/if}
          <div class="next">
            <h3>What can run next?</h3>
            {#if activityError || !readAt}
              <p>Preview unavailable. Wait for a fresh journal read.</p>
            {:else}
              {#if known}
                {#if candidates.length}
                  <p><strong>Dependencies clear:</strong> {candidates.map(item => item.title).join(', ')}</p>
                {:else}
                  <p>No unclaimed task with clear prerequisites shown.</p>
                {/if}
              {/if}
              <p class="muted">{guidance(run, readAt, activity.controller)} Start eligibility is unconfirmed.</p>
              {#if known && held.length}
                <details>
                  <summary>Why the rest is waiting ({held.length})</summary>
                  <ul>{#each held as item (item.work_id)}
                    <li><strong>{item.title}</strong> · {reason(item)}</li>
                  {/each}</ul>
                </details>
              {/if}
            {/if}
          </div>
          <div class="overview">
            <div>
              <h3>Observed progress</h3>
              {#if run.work.length}
                <strong>{done} of {run.work.length}{run.work_omitted ? ' shown' : ''} work {run.work.length === 1 ? 'item' : 'items'} complete</strong>
                <progress aria-label="Completed work shown" value={done} max={run.work.length}></progress>
                {#if milestones}
                  <p class="muted">Includes {milestones} review {milestones === 1 ? 'milestone' : 'milestones'} outside the approved task list.</p>
                {/if}
              {:else}No work reported{/if}
              {#if run.work_omitted}<small>{run.work_omitted} work {run.work_omitted === 1 ? 'item' : 'items'} omitted</small>{/if}
              {#if current.length}<p>{current[0].title} · {current[0].phase}{#if current.length > 1} · +{current.length - 1} more{/if}</p>{/if}
            </div>
            <div>
              <h3>Blockers</h3>
              {#each review as item}
                {@const result = earlier.find(attempt => attempt.work_id === item.work_id)}
                <p class="warning">{item.title} · {item.state}</p>
                {#if result && result !== latest && result.phase === item.state && result.detail}
                  <p class="excerpt">{result.detail}</p>
                {/if}
              {/each}
              {#each waiting.slice(0, 2) as item}
                <p>{item.title} · {item.blocked_by.length ? `Waiting on ${item.blocked_by.join(', ')}` : 'Blocked'}</p>
              {/each}
              {#if !review.length && !waiting.length}{blocked ? 'See last status' : 'None reported in shown work'}{/if}
              {#if waiting.length > 2}<small>+{waiting.length - 2} more in work details</small>{/if}
            </div>
            <div>
              <h3>Latest reported result</h3>
              {#if latest}
                <p><strong>{latest.phase}</strong> · {latest.title}</p>
                {#if latest.finished_at}<small>{stamp(latest.finished_at)}</small>{/if}
                {#if latest.detail}<p class="excerpt">{latest.detail}</p>{/if}
              {:else}No finished attempt shown{/if}
            </div>
          </div>
          {#if current.length}
            <h3>Unfinished attempts</h3>
            <ul>{#each current as attempt (attempt.attempt_id)}{@render attemptRow(attempt)}{/each}</ul>
          {/if}
          <details>
            <summary>Work details ({run.work.length} shown)</summary>
            {#if run.inference_slots != null}
              <p class="muted">{run.inference_slots} inference slots{#if run.verifier_slots != null} · {run.verifier_slots} verifier slots{/if}</p>
            {/if}
            <ul aria-label="Runner work">
              {#each run.work as work (work.work_id)}
                <Row title={work.title}>
                  {#snippet meta()}{work.state}{#if work.blocked_by.length} · Waiting on {work.blocked_by.join(', ')}{/if}{/snippet}
                </Row>
              {/each}
            </ul>
          </details>
          {#if earlier.length || run.attempts_omitted}
            <details>
              <summary>Earlier attempts ({earlier.length} shown)</summary>
              <ul>{#each earlier as attempt (attempt.attempt_id)}{@render attemptRow(attempt)}{/each}</ul>
              {#if run.attempts_omitted}<p>{run.attempts_omitted} additional attempts omitted.</p>{/if}
            </details>
          {/if}
          <div class="line controls">
            {#if session.value?.roles[project]}
              <a class="button" href={href.goal(project, run.intent_id)}>Inspect goal<span class="visually-hidden">: {run.title}</span></a>
            {/if}
            <button type="button" class="button" disabled>Steer</button>
            <button type="button" class="button" disabled>Pause</button>
            <details>
              <summary>Local controls only</summary>
              <p>This journal is read-only. On the runner host, check the approved policy and its time window. Use the project runner’s pause command to stop new admissions. For failed work, review the attempt before giving direction in a retry note.</p>
            </details>
          </div>
        </section>
      {/each}
      {#if activity.runs_omitted}<p>{activity.runs_omitted} earlier runs omitted.</p>{/if}
      {#if activity.outcomes_attempts.length || activity.outcomes_attempts_omitted}
        <details>
          <summary>Other recorded attempts ({activity.outcomes_attempts.length} shown)</summary>
          <ul>
            {#each activity.outcomes_attempts as attempt (attempt.attempt_id)}
              <Row title={attempt.title} href={href.goal(project, attempt.intent_id)}>
                {#snippet meta()}{attempt.intent_title} · {attempt.outcome ?? attempt.state}{#if !attempt.revision_current} · Prior revision{/if}
                  {#if attempt.detail} · {attempt.detail}{/if}{/snippet}
              </Row>
            {/each}
          </ul>
          {#if activity.outcomes_attempts_omitted}<p>{activity.outcomes_attempts_omitted} additional attempts omitted.</p>{/if}
        </details>
      {/if}
    {/if}
  </details>
{/if}

{#snippet attemptRow(attempt: Attempt)}
  <Row title={attempt.title}>
    {#snippet meta()}{attempt.phase}{#if attempt.started_at && attempt.finished_at == null} · Started {stamp(attempt.started_at)}{/if}{#if attempt.detail} · {attempt.detail}{/if}
      {#each timings as [key, label]}
        {@const ms = attempt.timing[key]}
        {#if ms != null} · {label}: {(ms / 1000).toFixed(1)} s{/if}
      {/each}
    {/snippet}
  </Row>
{/snippet}

<style>
  .activity, .run { margin-top: var(--space-4); padding: var(--space-4); border: 1px solid var(--color-border); border-radius: var(--radius-md); overflow-wrap: anywhere; }
  .run { background: var(--color-surface); }
  .line { display: flex; align-items: center; flex-wrap: wrap; gap: var(--space-2); }
  .line h2 { flex: 1 1 16rem; font-size: var(--text-xl); }
  .changes:not(:empty) { border-left: 3px solid var(--color-running); padding: var(--space-2) var(--space-3); background: var(--color-surface); font-size: var(--text-sm); }
  .next { padding: var(--space-3); background: var(--color-bg); border-left: 3px solid var(--color-running); border-radius: var(--radius-sm); }
  .next h3 { color: var(--color-text); font-size: var(--text-md); }
  .next p, .next details, .next li { margin-top: var(--space-1); }
  .next details { font-size: var(--text-sm); }
  .next summary { padding-block: var(--space-1); }
  .next ul { margin: 0; }
  select { max-width: 100%; }
  .overview { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 13rem), 1fr)); gap: 1px; background: var(--color-border); border: 1px solid var(--color-border); border-radius: var(--radius-md); overflow: hidden; }
  .overview > div { background: var(--color-bg); padding: var(--space-3); }
  h3 { font-size: var(--text-sm); color: var(--color-text-muted); margin: 0 0 var(--space-1); }
  progress { display: block; width: 100%; height: .6rem; margin-top: var(--space-2); accent-color: var(--color-ok); }
  .warning { color: var(--color-act); }
  .controls { padding-top: var(--space-3); border-top: 1px solid var(--color-border); }
  .controls details { font-size: var(--text-sm); }
  .controls button:disabled { color: var(--color-text-ambient); border-color: var(--color-border); background: transparent; cursor: not-allowed; }
  .controls a { color: var(--color-running); }
  .excerpt { display: -webkit-box; line-clamp: 3; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
  small, .muted, .excerpt { font-weight: 400; font-size: var(--text-sm); color: var(--color-text-muted); }
  @media (max-width: 36rem) { .activity { padding: var(--space-2); } .run { padding: var(--space-3); } }
  summary { cursor: pointer; font-weight: 600; }
  .activity > :not(summary), .run > :not(:first-child) { margin-top: var(--space-2); }
  label { display: block; }
  ul { padding: 0; list-style: none; }
</style>
