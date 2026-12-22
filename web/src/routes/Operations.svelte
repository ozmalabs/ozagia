<script lang="ts">
  import GraphViewport from '../components/GraphViewport.svelte';
  import { getJson } from '../lib/api';
  import { session } from '../lib/session.svelte';
  import { href } from '../lib/routes';
  import { operationsSource, views } from '../lib/studio-source';
  import type { ProjectsPayload } from '../lib/types';
  import { compose, focus, subset, transitions, type Graph, type Node } from '../lib/graph-programs';
  const source = operationsSource();
  let frames = $state.raw<ReturnType<typeof source.frames>>([]);
  let live = $state.raw<ReturnType<typeof source.read>>();
  let pausedAt = $state<number | null>(null);
  let center = $state(''), depth = $state(1), playing = $state(false);
  const current = $derived(pausedAt === null ? frames.length-1 : frames.findIndex(f=>f.snapshot.revision===pausedAt));
  const frame = $derived(frames[current] ?? live);
  const graph = $derived<Graph>(frame?.snapshot.graph ?? {nodes:[],edges:[]});
  const details = $derived(pausedAt === null ? live?.details ?? new Map<string,string>() : new Map<string,string>());
  const stamp = $derived(frame ? new Date(frame.at).toLocaleTimeString() : '');
  const events = $derived(current>0 ? transitions(frames[current-1].snapshot,frames[current].snapshot) : []);
  const changed = $derived(new Set(events.map(e=>e.id)));
  function discard() { source.reset(); live=undefined; frames=[]; selected=''; warnings=[]; scope=''; center=''; pausedAt=null; playing=false; }
  function seek(index:number) {
    pausedAt=frames[index]?.snapshot.revision ?? null;
    selected=''; center=''; playing=false;
  }
  $effect(()=>{
    if (!playing) return;
    if (current<0 || current>=frames.length-1) {playing=false; return;}
    const next = frames[current+1];
    const timer = setTimeout(()=>pausedAt=next.snapshot.revision,1000);
    return ()=>clearTimeout(timer);
  });

  const modes = ['Network','Dependencies','Workers'] as const;
  let mode = $state<typeof modes[number]>('Network');
  let warnings = $state<string[]>([]), error = $state('');
  let selected = $state(''), query = $state(''), scope = $state('');
  let refresh = $state(0), monitor = $state(false), busy = $state(false);
  let expanded = $state(false), limit = $state(40);
  $effect(() => {
    void session.value;
    discard();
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
        const result = source.read(data);
        live=result; frames=source.frames(); warnings=result.warnings; error='';
        if (pausedAt!==null && !frames.some(f=>f.snapshot.revision===pausedAt)) seek(-1);
        if (!graph.nodes.some(n=>n.id===center)) center='';
        if (!graph.nodes.some(n=>n.id===selected)) selected='';
        if (!graph.nodes.some(n=>n.group===scope)) scope='';
      } catch {
        if (controller.signal.aborted) return;
        discard();
        error='Project data unavailable. Check access and refresh.';
      } finally {
        if (!controller.signal.aborted) {
          busy=false;
          if (watching && !document.hidden) timer=window.setTimeout(load,5000);
        }
      }
    }
    function visibility() {
      if (document.hidden) { clearTimeout(timer); controller.abort(); discard(); }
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
  const neighborhood = $derived(center && scoped.nodes.some(n=>n.id===center) ? focus(scoped,center,depth,250) : null);
  const scene = $derived(compose(neighborhood?.graph ?? scoped,views[mode],{width:920,height:620}));
  const shown = $derived({nodes:scene.marks.map(m=>m.node),edges:scene.links});
  const matches = $derived(shown.nodes.filter(n=>[n.label,n.kind,n.state,n.group,details.get(n.id)].join(' ').toLowerCase().includes(query.toLowerCase().trim())));
  const highlight = $derived(query.trim()?new Set(matches.map(n=>n.id)):undefined);
  const chosen = $derived(scoped.nodes.find(n=>n.id===selected));
  const byId = $derived(new Map(scoped.nodes.map(n=>[n.id,n])));
  const neighbors = $derived(scoped.edges.filter(e=>e.source===selected||e.target===selected));
  function color(n:Node) {
    if (/^(failed|error|rejected|blocked|cancelled|canceled)$/.test(n.state??'') || (n.kind==='attempt' && details.get(n.id)==='failed')) return '#ff8277';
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
    <span>{pausedAt!==null?`Replay · ${stamp}`:busy?'Reading…':stamp?`${monitor?'Polling · 5s':'Snapshot'} · ${stamp}`:'No snapshot'}</span>
    <button aria-pressed={monitor} onclick={()=>monitor=!monitor}>{monitor?'Stop polling':'Monitor'}</button>
    <button disabled={busy} onclick={()=>refresh++}>Refresh</button>
    <button onclick={()=>expanded=!expanded}>{expanded?'Exit wide view':'Wide view'}</button>
  </header>
  <nav aria-label="Graph programs">
    {#each modes as name}<button aria-pressed={mode===name} onclick={()=>{mode=name;selected='';center='';limit=40;}}>{name}</button>{/each}
    <select aria-label="Project scope" bind:value={scope} onchange={()=>{selected='';center='';seek(-1);}}>
      <option value="">All visible projects</option>
      {#each projects as p}<option value={p.group}>{p.label}</option>{/each}
    </select>
  </nav>
  {#if frames.length>1}
    <div class="timeline">
      <button onclick={()=>{if(current===frames.length-1) seek(0); playing=!playing;}}>{playing?'Pause':'Play observations'}</button>
      <input aria-label="Observation" type="range" min="0" max={frames.length-1} value={current} oninput={e=>seek(e.currentTarget.valueAsNumber)}/>
      <span>{current+1} / {frames.length}</span>
      <button disabled={pausedAt===null} onclick={()=>seek(-1)}>Latest</button>
    </div>
  {/if}
  {#if neighborhood}
    <div class="timeline">
      <strong>Focus · {byId.get(center)?.label}</strong>
      <select aria-label="Focus depth" bind:value={depth}>{#each [1,2,3,4] as d}<option value={d}>{d} hops</option>{/each}</select>
      <span>{neighborhood.omittedNodes} outside focus · 250 node maximum</span>
      <button onclick={()=>center=''}>Clear focus</button>
    </div>
  {/if}
  <div class="metrics"><span><b>{workers.length}</b> worker refs</span><span><b>{active}</b> running attempts</span><span><b>{shown.nodes.length}</b> nodes</span><span><b>{shown.edges.length}</b> links</span><span><b>{shown.nodes.filter(n=>changed.has(n.id)).length}</b> changed since last read</span></div>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if warnings.length}<details><summary>Partial coverage · {warnings.length} warnings</summary>{#each warnings as warning}<p>{warning}</p>{/each}</details>{/if}
  <div class="display">
    <div class="stage">
      {#if shown.nodes.length}
        {#key mode+':'+scope}
          <GraphViewport {scene} {color} linkColor={(kind,node)=>kind==='depends'?'#ffbd68':color(node)} {selected} {highlight} {changed} onselect={id=>selected=id} style={views[mode].style}/>
        {/key}
      {:else}<p>{busy?'Reading project journals…':`No ${mode==='Workers'?'named workers':mode==='Dependencies'?'work items':'records'} in this snapshot.`}</p>{/if}
    </div>
    <aside>
      {#if chosen}
        <button onclick={()=>selected=''}>← Records</button>
        <h2>{chosen.label}</h2><p>{chosen.group} / {chosen.kind} · {chosen.state}</p>
        <p>{details.get(chosen.id)}</p>
        <button onclick={()=>{mode='Network';center=chosen.id;}}>Focus connections</button>
        {#if chosen.seq}<p>Journal sequence {chosen.seq}</p>{/if}
        <h3>Connections · {neighbors.length}</h3>
        {#each neighbors as edge}
          {@const other = byId.get(edge.source===selected?edge.target:edge.source)}
          {#if other}<button class="row" onclick={()=>{selected=other.id;if(!shown.nodes.some(n=>n.id===selected)){mode='Network';center='';}}}>{edge.source===selected?'→':'←'} {edge.kind} · {other.label}<small>{other.state}</small></button>{/if}
        {/each}
      {:else}
        <input type="search" aria-label="Find a record" placeholder="Filter records…" bind:value={query} oninput={()=>limit=40}/>
        {#if events.length}
          <details><summary>Observed changes</summary>
            {#each events.filter(e=>byId.has(e.id)).slice(0,40) as e}
              <button class="row" onclick={()=>{mode='Network'; center=''; selected=e.id;}}>{byId.get(e.id)?.label}<small>{e.kind==='state'?`${e.from ?? 'unknown'} → ${e.to ?? 'unknown'}`:e.kind}</small></button>
            {/each}
          </details>
        {/if}
        <h3>Records · {matches.length}</h3>
        {#each matches.slice(0,limit) as n (n.id)}<button class="row" onclick={()=>selected=n.id}><i style:color={color(n)}>◆</i> {n.label}<small>{n.kind} / {n.state} · {n.group}</small></button>{/each}
        {#if matches.length>limit}<button onclick={()=>limit+=40}>Show more</button>{/if}
      {/if}
    </aside>
  </div>
  <footer><span>◆ Running / active</span><span>◆ Queued / waiting</span><span>◆ Blocked / failed / cancelled</span><span>◆ Project / intent</span><span>◆ Other</span></footer>
  <p>{mode==='Workers'?'One tile per project-scoped worker reference. Status reflects visible attempts, not a heartbeat.':mode==='Dependencies'?'Arrows run from prerequisite to dependent work.':'Each cluster is a project. Lines connect intents, work, dependencies, attempts and assigned workers.'} Rings mark observed changes. Replay steps through up to 24 reads at one per second. Monitoring continues during replay. Drag to pan.</p>
</section>

<style>
  .deck{--stroke:#234055;background:#081522;color:#aecbdd;font:12px/1.5 ui-monospace,monospace;border:1px solid var(--stroke);border-radius:10px;overflow:hidden;color-scheme:dark}
  .expanded{position:fixed;inset:0;z-index:1000;overflow:auto;border-radius:0}
  header,nav,.metrics,footer,.timeline{display:flex;align-items:center;flex-wrap:wrap;gap:.5rem;padding:.75rem 1rem;border-bottom:1px solid var(--stroke)}
  .timeline input{flex:1;min-width:6rem;accent-color:#54ffca;cursor:pointer}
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
