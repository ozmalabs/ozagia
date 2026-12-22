<script lang="ts">
  import { tick } from 'svelte';
  import Alert from '../components/Alert.svelte';
  import GraphScene from '../components/GraphScene.svelte';
  import GraphViewport from '../components/GraphViewport.svelte';
  import { present } from '../lib/graph-programs';
  import { ApiError, describeError, getJson } from '../lib/api';
  import { href } from '../lib/routes';
  import { session } from '../lib/session.svelte';

  type Node = { id: string; label: string; key: string; type: string; raw_type: string; attrs: Record<string, unknown> };
  type Edge = { id: string; src: string; tgt: string; type: string };
  type View = {
    aperture: string; nodes: Node[]; edges: Edge[];
    snapshot: { head?: string; freshness?: string; generated_at?: string };
    provenance: { sources?: string[] };
    omitted: { nodes: number; edges: number; reason: string };
  };

  let apertures = $state<Record<string, { title?: string }>>({});
  let aperture = $state('architecture');
  let depth = $state<number | undefined>();
  let scope = $state('');
  let query = $state('');
  let view = $state<View | null>(null);
  let selectedId = $state('');
  let busy = $state(false);
  let error = $state('');
  let heading: HTMLHeadingElement | undefined = $state();
  const access = $derived(!!session.value && (session.value.mode !== 'oidc' || session.value.system));
  const nodes = $derived(new Map(view?.nodes.map((node) => [node.id, node])));
  const selected = $derived(nodes.get(selectedId));
  let layout = $state('Focus');
  let observation = $state(0);
  const quiet = new Set<string>();
  const codeScene = $derived.by(() => {
    if (!view || layout === 'Focus') return null;
    try {
      return present({source:'ozagia.index', revision:observation,
        aperture:{id:view.aperture,generation:observation,scope:scope||'workspace',
          omittedNodes:view.omitted.nodes,omittedEdges:view.omitted.edges,stale:view.snapshot.freshness==='stale'},
        graph:{
          nodes: view.nodes.map(n => ({id:n.id, label:n.label, kind:n.type || n.raw_type, group:n.type || n.raw_type})),
          edges: view.edges.map(e => ({source:e.src, target:e.tgt, kind:e.type}))
        }}, {schema:'ozma.experience/v1',layout:layout==='Orbit'?'orbit':layout==='Layers'?'layers':'matrix',
          style:layout==='Orbit'?'stars':layout==='Layers'?'paths':'tiles'}, {width:920,height:620}).scene;
    } catch { return null; }
  });
  const matches = $derived((view?.nodes ?? []).filter((node) => {
    const filter = query.trim().toLowerCase();
    return `${node.label} ${node.key} ${node.raw_type}`.toLowerCase().includes(filter);
  }));
  const outgoing = $derived(selected ? view?.edges.filter((edge) => edge.src === selected.id) ?? [] : []);
  const incoming = $derived(selected ? view?.edges.filter((edge) => edge.tgt === selected.id) ?? [] : []);

  async function load(signal: AbortSignal, nextScope = scope, nextDepth = depth) {
    busy = true;
    error = '';
    try {
      const next = await getJson<View>('/api/view', {
        aperture, node: nextScope || undefined, depth: nextDepth,
      }, signal);
      if (signal.aborted) return;
      view = next;
      observation++;
      scope = nextScope;
      depth = nextDepth;
      selectedId = next.nodes.some((node) => node.id === selectedId) ? selectedId : '';
    } catch (failure) {
      if (!signal.aborted) error = failure instanceof ApiError && failure.code === 'missing_graph'
        ? 'This workspace has no graph snapshot. Build the index from the workspace, then reload this view.'
        : describeError(failure);
    } finally {
      if (!signal.aborted) busy = false;
    }
  }

  let request: AbortController | undefined;
  $effect(() => {
    if (!access) return;
    const initial = new AbortController();
    getJson<typeof apertures>('/api/apertures', undefined, initial.signal).then((result) => {
      if (initial.signal.aborted) return;
      apertures = result;
      aperture = result.architecture ? 'architecture' : Object.keys(result)[0] ?? 'architecture';
      return load(initial.signal);
    }).catch((failure) => {
      if (!initial.signal.aborted) error = describeError(failure);
    });
    return () => {
      initial.abort();
      request?.abort();
    };
  });

  function apply(node = scope, layers = depth) {
    request?.abort();
    request = new AbortController();
    return load(request.signal, node, layers);
  }

  async function select(id: string) {
    selectedId = id;
    await tick();
    heading?.focus();
  }
</script>

<p><a href={href.system()}>System</a></p>
<h1 tabindex="-1">Code relationships</h1>
<p class="muted">Find a file or symbol and follow its relationships in the indexed graph.</p>

{#if session.value && !access}
  <p>Exploring this workspace graph requires console system access.</p>
{:else if access}
  <form onsubmit={(event) => { event.preventDefault(); void apply(); }}>
    <label>Graph aperture
      <select bind:value={aperture} disabled={!Object.keys(apertures).length}>
        {#each Object.entries(apertures) as [id, entry] (id)}<option value={id}>{entry.title || id}</option>{/each}
      </select>
    </label>
    <label>Relationship depth <input type="number" min="0" max="32" placeholder="Aperture default" bind:value={depth} /></label>
    <button class="button" disabled={busy || !Object.keys(apertures).length}>Apply view</button>
    {#if scope}<button class="button" type="button" disabled={busy} onclick={() => apply('')}>Clear node scope</button>{/if}
  </form>
  {#if busy}<p role="status">Reading the graph snapshot…</p>{/if}
  {#if error}<Alert urgent title={view ? 'Could not update the graph; showing the previous view' : 'Graph unavailable'}><p>{error}</p></Alert>{/if}
  {#if view}
    <p class="muted">Snapshot freshness: {view.snapshot.freshness ?? 'not recorded'} · {view.nodes.length} nodes · {view.edges.length} relationships.</p>
    {#if view.omitted.nodes || view.omitted.edges}
      <p class="muted">Outside this view: {view.omitted.nodes} nodes and {view.omitted.edges} relationships ({view.omitted.reason}).</p>
    {/if}
    {#if view.nodes.length}
      <label>Graph layout <select bind:value={layout}>
        {#each ['Focus','Orbit','Layers','Matrix'] as option}<option>{option}</option>{/each}
      </select></label>
      {#if codeScene}
        {#key layout}
          <div style="height: 30rem">
            <GraphViewport scene={codeScene} selected={selectedId} onselect={select} changed={quiet}
              color={n=>n.id===selectedId?'#fff':'#64e8da'} style={layout==='Orbit'?'stars':layout==='Layers'?'paths':'tiles'}/>
          </div>
        {/key}
      {:else if layout === 'Focus'}
        <GraphScene nodes={view.nodes} edges={view.edges} {selectedId} onselect={select} />
      {:else}
        <p role="alert">Studio could not validate this graph snapshot. Inspect the node list below.</p>
      {/if}
    {/if}
    <div class="explorer">
      <section aria-labelledby="find-node">
        <h2 id="find-node">Find a node</h2>
        <label>Filter by name, key, or type <input type="search" bind:value={query} /></label>
        {#if matches.length}
          <p class="muted">{matches.length > 40 ? `First 40 of ${matches.length} matches. Narrow the filter to see more.` : `${matches.length} matches.`}</p>
          <ul>
            {#each matches.slice(0, 40) as node (node.id)}
              <li><button type="button" class="button node" aria-current={selectedId === node.id ? 'true' : undefined}
                onclick={() => select(node.id)}>{node.label} <span>{node.raw_type}</span></button></li>
            {/each}
          </ul>
        {:else}<p>No nodes match this filter in the current view.</p>{/if}
      </section>
      <section aria-label="Selected node">
        {#if selected}
          <h2 tabindex="-1" bind:this={heading}>{selected.label}</h2>
          <p><code>{selected.key}</code> · {selected.raw_type}</p>
          <button class="button" type="button" disabled={busy || scope === selected.id}
            onclick={() => apply(selected?.id, depth ?? 1)}>Focus view on this node</button>
          {@render relationships('Outgoing relationships', outgoing, 'tgt')}
          {@render relationships('Incoming relationships', incoming, 'src')}
          <details><summary>Node data</summary><pre>{JSON.stringify(selected.attrs, null, 2)}</pre></details>
        {:else}
          <h2>Relationships</h2>
          <p>Select a node to see what it points to and what points to it.</p>
        {/if}
      </section>
    </div>
    <details>
      <summary>Snapshot provenance</summary>
      <p>Revision: <code>{view.snapshot.head ?? 'not recorded'}</code></p>
      {#if view.snapshot.generated_at}<p>Generated: {view.snapshot.generated_at}</p>{/if}
      {#each view.provenance.sources ?? [] as source}<p><code>{source}</code></p>{/each}
    </details>
  {/if}
{/if}

{#snippet relationships(title: string, edges: Edge[], endpoint: 'src' | 'tgt')}
  <h3>{title} ({edges.length})</h3>
  {#if edges.length}
    <ul>
      {#each edges as edge (edge.id)}
        {@const node = nodes.get(edge[endpoint])}
        <li>
          {#if node}<button type="button" class="button node" onclick={() => select(node.id)}>{node.label} <span>{edge.type}</span></button>
          {:else}<span>{edge.type} · {edge[endpoint]}</span>{/if}
        </li>
      {/each}
    </ul>
  {:else}<p class="muted">None in this aperture.</p>{/if}
{/snippet}

<style>
  .muted, .node span { color: var(--color-text-muted); }
  form, .explorer, details { margin-block: var(--space-4); }
  form { display: flex; flex-wrap: wrap; align-items: end; gap: var(--space-3); }
  label { display: grid; gap: var(--space-1); }
  input, select { min-width: 0; max-width: 100%; }
  .explorer { display: grid; grid-template-columns: minmax(0, 2fr) minmax(0, 3fr); gap: var(--space-4); }
  section { display: grid; align-content: start; gap: var(--space-2); padding: var(--space-3); border: 1px solid var(--color-border); border-radius: var(--radius-md); }
  section > button { justify-self: start; }
  ul { list-style: none; padding: 0; display: grid; gap: var(--space-1); }
  .node { display: flex; flex-wrap: wrap; justify-content: space-between; width: 100%; text-align: left; }
  .node[aria-current] { border-color: var(--color-act); }
  code, pre, .node, h2 { overflow-wrap: anywhere; }
  pre { white-space: pre-wrap; }
  summary { cursor: pointer; }
  @media (max-width: 48rem) { .explorer { grid-template-columns: minmax(0, 1fr); } }
</style>
