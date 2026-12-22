<script lang="ts">
  import GraphViewport from '../components/GraphViewport.svelte';
  import { getJson } from '../lib/api';
  import { session } from '../lib/session.svelte';
  import { href } from '../lib/routes';
  import { buildGraph } from '../lib/operations-graph';
  import type { ProjectsPayload } from '../lib/types';
  import { changes, layers, matrix, orbit, subset, validate, type Graph, type Node } from '../lib/graph-programs';

  const modes = ['Network','Dependencies','Workers'] as const;
  let mode = $state<typeof modes[number]>('Network');
  let graph = $state.raw<Graph>({nodes:[],edges:[]});
  let warnings = $state<string[]>([]), error = $state(''), stamp = $state('');
  let selected = $state(''), query = $state(''), scope = $state('');
  let changed = $state.raw(new Set<string>());
  let refresh = $state(0), monitor = $state(false), busy = $state(false);
  let expanded = $state(false), limit = $state(40);
  $effect(() => {
    void session.value;
    graph={nodes:[],edges:[]}; selected=''; stamp=''; warnings=[]; changed=new Set(); scope='';
  });
  $effect(() => {
    const identity = session.value;
    const watching = monitor;
    void refresh;
    let timer: number;
    const controller = new AbortController();
    async function load() {
      if (controller.signal.aborted) return;
      busy=true;
      try {
        const data = await getJson<ProjectsPayload>('/api/projects', undefined, controller.signal);
        if (controller.signal.aborted) return;
        const result = buildGraph(data);
        const next = validate({nodes:result.nodes.map(n=>({...n,group:n.project})).sort((a,b)=>a.id.localeCompare(b.id)),edges:result.edges});
        changed = changes(stamp ? graph : null,next);
        graph = next; warnings=result.warnings; error=''; stamp=new Date().toLocaleTimeString();
        if (!graph.nodes.some(n=>n.id===selected)) selected='';
        if (!graph.nodes.some(n=>n.group===scope)) scope='';
      } catch {
        if (controller.signal.aborted) return;
        graph={nodes:[],edges:[]}; warnings=[]; selected=''; scope=''; stamp=''; changed=new Set();
        error='Project data unavailable. Check access and refresh.';
      } finally {
        if (!controller.signal.aborted) {
          busy=false;
          if (watching && !document.hidden) timer=window.setTimeout(load,5000);
        }
      }
    }
    function visibility() {
      if (document.hidden) { clearTimeout(timer); controller.abort(); graph={nodes:[],edges:[]}; selected=''; stamp=''; warnings=[]; }
      else refresh++;
    }
    if (identity && !document.hidden) void load();
    document.addEventListener('visibilitychange',visibility);
    return () => {clearTimeout(timer); controller.abort(); document.removeEventListener('visibilitychange',visibility);};
  });
  const projects = $derived(graph.nodes.filter(n=>n.kind==='project'));
  const scoped = $derived(subset(graph,n=>!scope||n.group===scope));
  const workers = $derived(scoped.nodes.filter(n=>n.kind==='worker'));
  const active = $derived(scoped.nodes.filter(n=>n.kind==='attempt'&&n.state==='running').length);
  const shown = $derived(mode==='Network'?scoped:subset(scoped,n=>n.kind===(mode==='Workers'?'worker':'work')));
  const scene = $derived((mode==='Workers'?matrix:mode==='Network'?orbit:layers)(shown,{width:920,height:620}));
  const matches = $derived(shown.nodes.filter(n=>[n.label,n.kind,n.state,n.group,n.detail].join(' ').toLowerCase().includes(query.toLowerCase().trim())));
  const highlight = $derived(query.trim()?new Set(matches.map(n=>n.id)):undefined);
  const chosen = $derived(scoped.nodes.find(n=>n.id===selected));
  const byId = $derived(new Map(scoped.nodes.map(n=>[n.id,n])));
  const neighbors = $derived(scoped.edges.filter(e=>e.source===selected||e.target===selected));
  function color(n:Node) {
    if (/^(failed|error|rejected|blocked|cancelled|canceled)$/.test(n.state??'') || (n.kind==='attempt' && n.detail==='failed')) return '#ff8277';
    if (/^(running|active)$/.test(n.state??'')) return '#54ffca';
    if (/^(queued|waiting|pending)$/.test(n.state??'')) return '#ffc471';
    return n.kind==='project'||n.kind==='intent'?'#bc9cff':'#73bddd';
  }
</script>

<a href={href.projects()}>← Projects</a>
<h1 tabindex="-1">Worker activity</h1>
<section class="deck" class:expanded aria-label="Project operations monitor">
  <header>
    <strong>OZAGIA <i>/</i> OPERATIONS</strong>
    <span>{busy?'Reading…':stamp?`${monitor?'Polling · 5s':'Snapshot'} · ${stamp}`:'No snapshot'}</span>
    <button aria-pressed={monitor} onclick={()=>monitor=!monitor}>{monitor?'Stop polling':'Monitor'}</button>
    <button disabled={busy} onclick={()=>refresh++}>Refresh</button>
    <button onclick={()=>expanded=!expanded}>{expanded?'Exit wide view':'Wide view'}</button>
  </header>
  <nav aria-label="Graph programs">
    {#each modes as name}<button aria-pressed={mode===name} onclick={()=>{mode=name;selected='';limit=40;}}>{name}</button>{/each}
    <select aria-label="Project scope" bind:value={scope} onchange={()=>selected=''}>
      <option value="">All visible projects</option>
      {#each projects as p}<option value={p.group}>{p.label}</option>{/each}
    </select>
  </nav>
  <div class="metrics"><span><b>{workers.length}</b> worker refs</span><span><b>{active}</b> running attempts</span><span><b>{shown.nodes.length}</b> nodes</span><span><b>{shown.edges.length}</b> links</span><span><b>{shown.nodes.filter(n=>changed.has(n.id)).length}</b> changed since last read</span></div>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if warnings.length}<details><summary>Partial coverage · {warnings.length} warnings</summary>{#each warnings as warning}<p>{warning}</p>{/each}</details>{/if}
  <div class="display">
    <div class="stage">
      {#if shown.nodes.length}
        {#key mode+':'+scope}
          <GraphViewport {scene} {color} linkColor={(kind,node)=>kind==='depends'?'#ffbd68':color(node)} {selected} {highlight} {changed} onselect={id=>selected=id} style={mode==='Network'?'stars':mode==='Workers'?'tiles':'paths'}/>
        {/key}
      {:else}<p>{busy?'Reading project journals…':`No ${mode==='Workers'?'named workers':mode==='Dependencies'?'work items':'records'} in this snapshot.`}</p>{/if}
    </div>
    <aside>
      {#if chosen}
        <button onclick={()=>selected=''}>← Records</button>
        <h2>{chosen.label}</h2><p>{chosen.group} / {chosen.kind} · {chosen.state}</p>
        <p>{chosen.detail}</p>
        {#if chosen.seq}<p>Journal sequence {chosen.seq}</p>{/if}
        <h3>Connections · {neighbors.length}</h3>
        {#each neighbors as edge}
          {@const other = byId.get(edge.source===selected?edge.target:edge.source)}
          {#if other}<button class="row" onclick={()=>{selected=other.id;if(!shown.nodes.some(n=>n.id===selected))mode='Network';}}>{edge.source===selected?'→':'←'} {edge.kind} · {other.label}<small>{other.state}</small></button>{/if}
        {/each}
      {:else}
        <input type="search" aria-label="Find a record" placeholder="Filter records…" bind:value={query} oninput={()=>limit=40}/>
        <h3>Records · {matches.length}</h3>
        {#each matches.slice(0,limit) as n (n.id)}<button class="row" onclick={()=>selected=n.id}><i style:color={color(n)}>◆</i> {n.label}<small>{n.kind} / {n.state} · {n.group}</small></button>{/each}
        {#if matches.length>limit}<button onclick={()=>limit+=40}>Show more</button>{/if}
      {/if}
    </aside>
  </div>
  <footer><span>◆ Running / active</span><span>◆ Queued / waiting</span><span>◆ Blocked / failed / cancelled</span><span>◆ Project / intent</span><span>◆ Other</span></footer>
  <p>{mode==='Workers'?'One tile per project-scoped worker reference. Status reflects visible attempts, not a heartbeat.':mode==='Dependencies'?'Arrows run from prerequisite to dependent work.':'Each cluster is a project. Lines connect intents, work, dependencies, attempts and assigned workers.'} Rings mark newly observed records or changes between reads. Drag to pan.</p>
</section>

<style>
  .deck{--stroke:#234055;background:#081522;color:#aecbdd;font:12px/1.5 ui-monospace,monospace;border:1px solid var(--stroke);border-radius:10px;overflow:hidden;color-scheme:dark}
  .expanded{position:fixed;inset:0;z-index:1000;overflow:auto;border-radius:0}
  header,nav,.metrics,footer{display:flex;align-items:center;flex-wrap:wrap;gap:.5rem;padding:.75rem 1rem;border-bottom:1px solid var(--stroke)}
  strong{letter-spacing:.15em;color:#e5f9ff;margin-right:auto}i{font-style:normal;color:#54ffca}
  button,select,input{color:#d7eaf6;background:#0d2233;border:1px solid #355269;padding:.5rem .7rem;border-radius:5px;font:inherit;cursor:pointer;max-width:100%}
  button:hover,button[aria-pressed=true]{background:#103939;color:#77ffda;border-color:#35cba9}
  select{margin-left:auto}input{width:100%;cursor:text}.metrics{gap:1rem}b{font-size:1rem;color:white}
  .display{display:grid;grid-template-columns:minmax(0,1fr) 16rem;--h:clamp(26rem,59vh,55rem)}.expanded .display{--h:max(25rem,calc(100dvh - 18rem))}
  aside,.stage{height:var(--h)}aside{border-left:1px solid var(--stroke);overflow:auto;padding:.8rem;overflow-wrap:anywhere}
  .row{display:block;width:100%;text-align:left;background:none;border:none;border-radius:0;border-bottom:1px solid var(--stroke);padding:.65rem .25rem}small{display:block;color:#aecbdd;font-size:11px}
  h2,h3{font:inherit;font-weight:bold;color:#e7f6ff;margin:.8rem 0}h2{font-size:1.1rem}
  footer{color:#73bddd;gap:1rem;border-top:1px solid var(--stroke)}footer span:first-child{color:#54ffca}footer span:nth-child(2),details{color:#ffc471}footer span:nth-child(3),[role=alert]{color:#ff8277}footer span:nth-child(4){color:#bc9cff}
  .deck>p,details,.stage p{padding:.7rem 1rem;margin:0}summary{cursor:pointer}
  @media(max-width:760px){.display{grid-template-columns:100%}aside{height:16rem;border-top:1px solid var(--stroke)}select{margin:0}.stage{height:23rem}}
</style>
