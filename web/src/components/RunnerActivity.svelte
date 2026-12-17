<script lang="ts">
  import Alert from './Alert.svelte';
  import Chip from './Chip.svelte';
  import Row from './Row.svelte';
  import { describeError, getJson } from '../lib/api';
  import { href } from '../lib/routes';
  import { session } from '../lib/session.svelte';

  type Attempt = {
    attempt_id: string; title: string; phase: string; finished_at: number | null;
    detail: string | null; timing: Record<string, number | null>;
  };
  type Activity = {
    controller: string;
    runs: { intent_id: string; title: string; paused: boolean; last_status: string | null;
      inference_slots?: number | null; verifier_slots?: number | null;
      work: { work_id: string; title: string; state: string; blocked_by: string[] }[];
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
  let expanded = $state(false);
  let reload = $state(0);
  const authorized = $derived(!!session.value && (session.value.runner_access ??
    (session.value.signed_in && (session.value.mode !== 'oidc' || session.value.system))));
  const timings = [
    ['inference_slot_ms', 'Inference'], ['verification_wait_ms', 'Verifier queue'],
    ['verification_ms', 'Verification'], ['task_elapsed_ms', 'Total'],
  ];

  $effect(() => {
    void reload;
    if (!authorized || !expanded) return;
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
    if (!authorized || !expanded || !selected) return;
    const request = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    activity = null;
    activityError = '';

    async function refresh() {
      try {
        if (!document.hidden) {
          const next = await getJson<Activity>('/api/runner-activity', { project_id: selected }, request.signal);
          if (!request.signal.aborted) {
            activity = next;
            activityError = '';
          }
        }
      } catch (error) {
        if (!request.signal.aborted) activityError = describeError(error);
      } finally {
        if (!request.signal.aborted) timer = setTimeout(refresh, 5000);
      }
    }

    void refresh();
    return () => {
      request.abort();
      clearTimeout(timer);
    };
  });
</script>

{#if authorized}
  <details class="activity" bind:open={expanded}>
    <summary>Project runner activity</summary>
    <p class="muted">Follow work recorded in project journals, including unattended runs.</p>
    {#if projectsError}
      <Alert urgent title="Could not list runner projects"><p>{projectsError}</p></Alert>
      <button type="button" class="button" onclick={() => reload++}>Try again</button>
    {:else if readingProjects && !projects.length}
      <p role="status">Reading runner projects…</p>
    {:else if projects.length}
      <label for="runner-project">Project journal</label>
      <select id="runner-project" bind:value={project}>
        {#each projects as entry}<option value={entry.id}>{entry.name}</option>{/each}
      </select>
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
      <p class="muted">{activity.controller === 'not observable from this server'
        ? 'The journal records this activity. This server cannot observe the runner process.'
        : `Runner controller: ${activity.controller}.`}</p>
      {#if !activity.runs.length && !activity.outcomes_attempts.length}
        <p>No runner or Outcomes attempts have been recorded for this project.</p>
      {/if}
      {#each activity.runs as run (run.intent_id)}
        {@const current = run.attempts.filter((attempt) => attempt.finished_at == null)}
        {@const earlier = run.attempts.filter((attempt) => attempt.finished_at != null)}
        <section class="run" aria-label={run.title}>
          <h3><a href={href.goal(project, run.intent_id)}>{run.title}</a></h3>
          <Chip label={run.paused ? 'Paused' : (run.last_status ?? 'Approved')} tone={run.paused ? 'act' : 'neutral'} />
          {#if run.inference_slots != null}
            <p class="muted">{run.inference_slots} inference slots{#if run.verifier_slots != null} · {run.verifier_slots} verifier slots{/if}</p>
          {/if}
          {#if current.length}
            <h4>In progress</h4>
            <ul>{#each current as attempt (attempt.attempt_id)}{@render attemptRow(attempt)}{/each}</ul>
          {/if}
          <ul aria-label="Runner work">
            {#each run.work.filter((work) => work.state !== 'completed') as work (work.work_id)}
              <Row title={work.title}>
                {#snippet meta()}{work.state}{#if work.blocked_by.length} · Waiting on {work.blocked_by.join(', ')}{/if}{/snippet}
              </Row>
            {/each}
          </ul>
          {#if run.work.some((work) => work.state === 'completed')}
            <details>
              <summary>Completed work</summary>
              <ul>
                {#each run.work.filter((work) => work.state === 'completed') as work (work.work_id)}
                  <Row title={work.title} />
                {/each}
              </ul>
            </details>
          {/if}
          {#if earlier.length || run.attempts_omitted}
            <details>
              <summary>Earlier attempts ({earlier.length} shown)</summary>
              <ul>{#each earlier as attempt (attempt.attempt_id)}{@render attemptRow(attempt)}{/each}</ul>
              {#if run.attempts_omitted}<p>{run.attempts_omitted} additional attempts omitted.</p>{/if}
            </details>
          {/if}
          {#if run.work_omitted}<p>{run.work_omitted} work items omitted from the report.</p>{/if}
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
    {#snippet meta()}{attempt.phase}{#if attempt.detail} · {attempt.detail}{/if}
      {#each timings as [key, label]}
        {@const ms = attempt.timing[key]}
        {#if ms != null} · {label}: {(ms / 1000).toFixed(1)} s{/if}
      {/each}
    {/snippet}
  </Row>
{/snippet}

<style>
  .activity, .run { margin-top: var(--space-4); padding: var(--space-3); border: 1px solid var(--color-border); border-radius: var(--radius-md); }
  summary { cursor: pointer; font-weight: 600; }
  .activity > :not(summary), .run > :not(h3) { margin-top: var(--space-2); }
  label { display: block; }
  ul { padding: 0; list-style: none; }
  .muted { color: var(--color-text-muted); }
</style>
