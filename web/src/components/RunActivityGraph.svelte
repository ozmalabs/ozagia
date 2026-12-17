<script lang="ts">
  import GraphScene from './GraphScene.svelte';
  import Chip from './Chip.svelte';
  import type { RunView } from '../lib/types';

  let { view, connected }: { view: RunView; connected: boolean } = $props();
  const coordinator = 'coordinator';
  let selectedId = $state(coordinator);
  let open = $state(false);
  let stage: HTMLElement | undefined = $state();
  let fullscreen = $state(false);
  let fullscreenError = $state('');
  const canFullscreen = typeof document !== 'undefined' && !!document.fullscreenEnabled;
  let signals = $state<Record<string, number>>({});
  let previous = new Map<string, { calls: number; edits: number; changes: string }>();

  $effect(() => {
    const next = new Map<string, { calls: number; edits: number; changes: string }>();
    const updates: Record<string, number> = {};
    for (const agent of view.agents) {
      const id = `worker:${agent.id}`;
      const current = { calls: agent.calls, edits: agent.edits, changes: JSON.stringify(agent.changes) };
      const before = previous.get(id);
      if (open && connected && view.state === 'running' && agent.status === 'Running' && before &&
          (current.calls > before.calls || current.edits > before.edits || current.changes !== before.changes)) {
        updates[id] = performance.now();
      }
      next.set(id, current);
    }
    previous = next;
    if (Object.keys(updates).length) signals = updates;
    else if (!connected || view.state !== 'running') signals = {};
  });

  const graph = $derived.by(() => {
    const nodes = [{ id: coordinator, label: 'Coordinator' }];
    const edges: { src: string; tgt: string }[] = [];
    const activeIds: string[] = [];
    const running = view.state === 'running';
    if (running && connected && view.status.coordinator === 'Working') activeIds.push(coordinator);
    for (const agent of view.agents) {
      const id = `worker:${agent.id}`;
      nodes.push({ id, label: agent.title });
      edges.push({ src: coordinator, tgt: id });
      if (running && connected && agent.status === 'Running') activeIds.push(id);
      for (const change of new Set(agent.changes)) {
        const file = `file:${change}`;
        if (!nodes.some((node) => node.id === file)) nodes.push({ id: file, label: change });
        edges.push({ src: id, tgt: file });
      }
    }
    return { nodes, edges, activeIds };
  });
  const worker = $derived(view.agents.find((agent) => `worker:${agent.id}` === selectedId));
  const file = $derived(selectedId.startsWith('file:') ? selectedId.slice(5) : null);
  const reporters = $derived(file ? view.agents.filter((agent) => agent.changes.includes(file)) : []);
  const activeCount = $derived(view.state === 'running' ? view.status.active_workers : 0);

  async function toggleFullscreen() {
    if (!stage) return;
    fullscreenError = '';
    try {
      if (document.fullscreenElement === stage) await document.exitFullscreen();
      else await stage.requestFullscreen();
    } catch {
      fullscreenError = 'Fullscreen is unavailable here. The activity graph is still available on this page.';
    }
  }
</script>

<svelte:document onfullscreenchange={() => (fullscreen = document.fullscreenElement === stage)} />

<details class="activity" bind:open>
  <summary>Activity graph · {activeCount} active {activeCount === 1 ? 'worker' : 'workers'}{#if view.state === 'running' && !connected} last reported{/if}</summary>
  {#if open}
    <div class="stage" bind:this={stage}>
      <div class="stage-bar">
        <p class="stage-state">
          <Chip label={view.state === 'running' ? (connected ? 'Live activity' : 'Last reported activity') : 'Recorded activity'}
            tone={view.state === 'running' && connected ? 'running' : 'neutral'} />
          <span>{activeCount} active {activeCount === 1 ? 'worker' : 'workers'}</span>
        </p>
        {#if canFullscreen}
          <button type="button" class="button" onclick={toggleFullscreen}>
            {fullscreen ? 'Exit fullscreen' : 'Open graph fullscreen'}
          </button>
        {/if}
      </div>
      {#if fullscreenError}<p role="status">{fullscreenError}</p>{/if}
      <div class="stage-body">
        <div class="scene">
            <p class="muted">Follow the coordinator, worker activity, and file changes reported by workers. A reported change is not a verification.</p>
            <GraphScene nodes={graph.nodes} edges={graph.edges} activeIds={graph.activeIds} {signals} {selectedId}
              centerId={coordinator} sceneLabel="Run activity" alternative="activity selector" onselect={(id) => (selectedId = id)} />
        </div>
        <div class="inspect">
          {#if view.agents.length}
            <ul class="lanes" aria-label="Worker activity">
              {#each view.agents as agent (agent.id)}
                <li>
                  <button type="button" class="button lane" aria-pressed={selectedId === `worker:${agent.id}`}
                    onclick={() => (selectedId = `worker:${agent.id}`)}>
                    <span>{agent.title}</span>
                    <span class:running={graph.activeIds.includes(`worker:${agent.id}`)}>
                      {view.state !== 'running' && agent.status === 'Running' ? 'Last reported running' : agent.status}
                      · {agent.calls} calls · {agent.edits} edits
                    </span>
                  </button>
                </li>
              {/each}
            </ul>
          {/if}
          <label>Inspect activity
            <select bind:value={selectedId}>
              {#each graph.nodes as node (node.id)}<option value={node.id}>{node.label}</option>{/each}
            </select>
          </label>
          {#if worker}
            <div>
              <h3>{worker.title}</h3>
              <p><Chip label={view.state !== 'running' && worker.status === 'Running' ? 'Last reported running' : worker.status}
                tone={view.state === 'running' && connected && worker.status === 'Running' ? 'running' : 'neutral'} /> · {worker.role}</p>
              {#if worker.detail}<p>{worker.detail}</p>{/if}
              <p>{worker.calls} calls · {worker.edits} edits reported</p>
              {#if worker.changes.length}
                <ul>
                  {#each new Set(worker.changes) as change}
                    <li><button type="button" class="button" data-variant="quiet" onclick={() => (selectedId = `file:${change}`)}>{change}</button></li>
                  {/each}
                </ul>
              {/if}
            </div>
          {:else if file && reporters.length}
            <div>
              <h3>{file}</h3>
              <p>Reported by {reporters.map((agent) => agent.title).join(', ')}.</p>
            </div>
          {:else}
            <div>
              <h3>Coordinator</h3>
              <p>{view.status.coordinator}{#if view.status.phase} · {view.status.phase}{/if}</p>
              {#if !view.agents.length}<p>No workers have been reported for this run yet.</p>{/if}
            </div>
          {/if}
        </div>
      </div>
    </div>
  {/if}
</details>

<style>
  .activity { margin-top: var(--space-4); padding: var(--space-3); border: 1px solid var(--color-border); border-radius: var(--radius-md); }
  summary { cursor: pointer; font-weight: 600; }
  .stage { margin-top: var(--space-3); }
  .stage-bar, .stage-state { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
  .stage-bar { justify-content: space-between; }
  .stage:fullscreen { padding: var(--space-4); background: var(--color-bg); color: var(--color-text); overflow: auto; }
  .stage:fullscreen .stage-bar { position: sticky; top: 0; z-index: 1; padding-block: var(--space-2); background: var(--color-bg); }
  .stage:fullscreen .stage-body { display: grid; grid-template-columns: minmax(0, 3fr) minmax(15rem, 1fr); gap: var(--space-4); }
  .stage:fullscreen .inspect { align-content: start; padding-top: var(--space-3); }
  .stage:fullscreen .scene { --graph-height: clamp(17rem, 70vh, 62rem); }
  @media (max-width: 48rem) {
    .stage:fullscreen .stage-body { grid-template-columns: minmax(0, 1fr); }
    .stage:fullscreen .scene { --graph-height: clamp(15rem, 55vh, 30rem); }
  }
  .muted { margin-top: var(--space-2); color: var(--color-text-muted); }
  .inspect { display: grid; gap: var(--space-3); overflow-wrap: anywhere; }
  label { display: grid; gap: var(--space-1); justify-items: start; }
  select { max-width: 100%; }
  ul { padding-inline-start: var(--space-4); }
  .lanes { display: grid; gap: var(--space-1); list-style: none; padding: 0; }
  .lane { display: flex; flex-wrap: wrap; justify-content: space-between; gap: var(--space-2); width: 100%; text-align: left; }
  .lane[aria-pressed='true'] { border-color: var(--color-act); }
  .lane span + span { color: var(--color-text-muted); }
  .lane .running { color: var(--color-running); }
</style>
