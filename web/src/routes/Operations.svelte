<script lang="ts">
  import GraphViewport from '../components/GraphViewport.svelte';
  import ExperienceEditor from '../components/ExperienceEditor.svelte';
  import { encodeCapture, semanticLevel, semanticGraph, type SemanticLevel, type Preset } from '../lib/graph-programs';
  import { getJson } from '../lib/api';
  import { session } from '../lib/session.svelte';
  import { href } from '../lib/routes';
  import { operationsSource, views } from '../lib/studio-source';
  import type { ProjectsPayload } from '../lib/types';
  import { aggregate, applyMaterials, compose, encodeRecording, focus, newLinks, subset, transitions, type Graph, type Node } from '../lib/graph-programs';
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
  const signals = $derived(new Set(events.map(e=>e.id)));
  const links = $derived(current>0 ? newLinks(frames[current-1].snapshot,frames[current].snapshot) : undefined);
  let grouping = $state<'' | 'group' | 'group-kind' | 'group-state' | 'auto'>('');
  let zoom = $state(1), yaw = $state(0), pitch = $state(0);
  let previousLevel: SemanticLevel | undefined;
  function rotate(dx:number,dy:number) {
    yaw=(yaw+dx)%(2*Math.PI);
    pitch=Math.min(1.56,Math.max(-1.56,pitch-dy));
  }
  function inspect(id:string) { grouping=''; center=''; selected=id; limit=40; }
  let captureError = $state('');
  function download(compact=false) {
    captureError='';
    if (!scope || !frames.length || busy) return;
    if (!window.confirm(`Save ${frames.length} observations for ${scope}? This includes all visible project labels, IDs and links, regardless of the current filter. The local file remains readable after access changes.`)) return;
    const observations=frames.map(({at,snapshot}) => ({at,snapshot:{...snapshot,
      aperture:{...snapshot.aperture,scope:`project:${scope}`},graph:subset(snapshot.graph,n=>n.group===scope)}}));
    let text: string;
    try { text = compact ? encodeCapture(observations) : encodeRecording(observations); }
    catch { captureError='This sample window exceeds the capture limits. Try a shorter recording.'; return; }
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text],{type:compact?'application/x-ndjson':'application/json'}));
    link.download = `studio-observations-${Date.now()}.${compact?'jsonl':'json'}`;
    link.click();
    setTimeout(()=>URL.revokeObjectURL(link.href),1000);
  }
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
  let edits = $state<Partial<Record<typeof mode, Preset>>>({});
  const preset = $derived<Preset>(edits[mode] ?? {schema:'ozma.graph-preset/v1',name:mode,experience:views[mode]});
  const spatial = $derived(preset.experience.layout==='spatial');
  function resetCamera() { yaw=0; pitch=0; }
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
        if (!graph.nodes.some(n=>n.id===selected) && !clusters?.members.has(selected)) selected='';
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
  const filtered = $derived(mode==='Workers' ? subset(scoped,n=>n.kind==='worker') : mode==='Dependencies' ? subset(scoped,n=>n.kind==='work') : neighborhood?.graph ?? scoped);
  const level = $derived(semanticLevel(filtered.nodes.length,zoom,previousLevel));
  $effect(()=>{previousLevel=grouping==='auto'?level:undefined;});
  const clusters = $derived(grouping==='auto'?semanticGraph(filtered,level):grouping ? aggregate(filtered,grouping) : null);
  const baseScene = $derived(compose(clusters?.graph ?? filtered, {...preset.experience,nodeKinds:undefined},{width:920,height:620},{yaw,pitch}));
  const styled = $derived(preset.materials?.length ? applyMaterials(baseScene,preset.materials) : undefined);
  const scene = $derived(styled?.scene ?? baseScene);
  const changed = $derived(clusters ? new Set([...clusters.members].filter(([,ids])=>ids.some(id=>signals.has(id))).map(([id])=>id)) : signals);
  const shown = $derived({nodes:scene.marks.map(m=>m.node),edges:scene.links});
  const matches = $derived(shown.nodes.filter(n=>[n.label,n.kind,n.state,n.group,details.get(n.id)].join(' ').toLowerCase().includes(query.toLowerCase().trim())));
  const highlight = $derived(query.trim()?new Set(matches.map(n=>n.id)):undefined);
  const chosen = $derived(scoped.nodes.find(n=>n.id===selected));
  const cluster = $derived(clusters?.graph.nodes.find(n=>n.id===selected));
  const members = $derived(clusters?.members.get(selected) ?? []);
  const byId = $derived(new Map(scoped.nodes.map(n=>[n.id,n])));
  const neighbors = $derived(scoped.edges.filter(e=>e.source===selected||e.target===selected));
  function color(n:Node) {
    const override=styled?.colors.get(n.id);
    if(override)return override;
    const key = n.kind==='attempt' && details.get(n.id)==='failed' ? 'failed' : n.state;
    const palette = preset.experience.palette;
    if (palette && key && Object.hasOwn(palette,key)) return palette[key];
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
    <select aria-label="Group records" bind:value={grouping} onchange={()=>{selected='';center='';limit=40;query='';}}>
      <option value="">Individual records</option>
      <option value="auto">Semantic zoom</option>
      <option value="group">By project</option>
      <option value="group-kind">Project and type</option>
      <option value="group-state">Project and state</option>
    </select>
    <select aria-label="Project scope" bind:value={scope} onchange={()=>{selected='';center='';seek(-1);}}>
      <option value="">All visible projects</option>
      {#each projects as p}<option value={p.group}>{p.label}</option>{/each}
    </select>
  </nav>
  {#key mode}
    <ExperienceEditor value={preset} onchange={next=>{edits[mode]=next;}} onreset={()=>{delete edits[mode];resetCamera();}} />
  {/key}
  {#if spatial || grouping==='auto'}
    <div class="timeline">
      {#if grouping==='auto'}<span>Detail level: {level} · {zoom.toFixed(1)}×</span>{/if}
      {#if spatial}
        <strong>Spatial camera</strong>
        <button aria-label="Rotate left" onclick={()=>rotate(-.35,0)}>←</button>
        <button aria-label="Rotate right" onclick={()=>rotate(.35,0)}>→</button>
        <button aria-label="Tilt up" onclick={()=>rotate(0,-.25)}>↑</button>
        <button aria-label="Tilt down" onclick={()=>rotate(0,.25)}>↓</button>
        <button onclick={resetCamera}>Reset camera</button>
      {/if}
    </div>
  {/if}
  {#if frames.length>1}
    <div class="timeline">
      <button onclick={()=>{if(current===frames.length-1) seek(0); playing=!playing;}}>{playing?'Pause':'Play observations'}</button>
      <input aria-label="Observation" type="range" min="0" max={frames.length-1} value={current} oninput={e=>seek(e.currentTarget.valueAsNumber)}/>
      <span>{current+1} / {frames.length}</span>
      <button disabled={pausedAt===null} onclick={()=>seek(-1)}>Latest</button>
      {#if scope}
        <button disabled={busy} onclick={()=>download()}>Save project recording</button>
        <button disabled={busy} onclick={()=>download(true)}>Save delta capture</button>
        {#if captureError}<span role="alert">{captureError}</span>{/if}
      {/if}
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
  <div class="metrics"><span><b>{workers.length}</b> worker refs</span><span><b>{active}</b> running attempts</span><span><b>{shown.nodes.length}</b> {clusters?'groups':'nodes'}</span><span><b>{shown.edges.length}</b> {clusters?'group links':'links'}</span><span><b>{shown.nodes.filter(n=>changed.has(n.id)).length}</b> changed since last read</span></div>
  {#if error}<p role="alert">{error}</p>{/if}
  {#if warnings.length}<details><summary>Partial coverage · {warnings.length} warnings</summary>{#each warnings as warning}<p>{warning}</p>{/each}</details>{/if}
  <div class="display">
    <div class="stage">
      {#if shown.nodes.length}
        {#key mode+':'+scope+':'+grouping}
          <GraphViewport {scene} {color} linkColor={(kind,node)=>kind==='depends'?'#ffbd68':color(node)} {selected} {highlight} {changed} observation={frame?.snapshot.revision} links={clusters?undefined:links} onselect={id=>{selected=id;limit=40;}} style={preset.experience.style} onrotate={spatial?rotate:undefined} onzoom={z=>{zoom=z;}}/>
        {/key}
      {:else}<p>{busy?'Reading project journals…':`No ${mode==='Workers'?'named workers':mode==='Dependencies'?'work items':'records'} in this snapshot.`}</p>{/if}
    </div>
    <div class="inspector">
      {#if cluster && clusters}
        <button onclick={()=>selected=''}>← Groups</button>
        <h2>{cluster.label}</h2>
        <p>{members.length} records · {clusters.internal.get(selected) ?? 0} internal links</p>
        {#each Object.entries(clusters.states.get(selected) ?? {}) as [state,count]}
          <p>{state} · {count}</p>
        {/each}
        {#each clusters.graph.edges.filter(e=>e.source===selected||e.target===selected) as edge}
          {@const other = clusters.graph.nodes.find(n=>n.id===(edge.source===selected?edge.target:edge.source))}
          {#if other}<button class="row" onclick={()=>{selected=other.id; limit=40;}}>{edge.source===selected?'→':'←'} {other.label}<small>{edge.kind} × {clusters.weights.get(edge)}</small></button>{/if}
        {/each}
        <h3>Inspect a member</h3>
        {#each members.slice(0,limit) as id (id)}
          {@const member = byId.get(id)}
          {#if member}<button class="row" onclick={()=>inspect(id)}>{member.label}<small>{member.kind} / {member.state}</small></button>{/if}
        {/each}
        {#if members.length>limit}<button onclick={()=>limit+=40}>Show more</button>{/if}
      {:else if chosen}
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
              <button class="row" onclick={()=>{mode='Network'; inspect(e.id);}}>{byId.get(e.id)?.label}<small>{e.kind==='state'?`${e.from ?? 'unknown'} → ${e.to ?? 'unknown'}`:e.kind}</small></button>
            {/each}
          </details>
        {/if}
        <h2>{clusters?'Groups':'Records'} · {matches.length}</h2>
        {#each matches.slice(0,limit) as n (n.id)}<button class="row" onclick={()=>{selected=n.id;limit=40;}}><i style:color={color(n)}>◆</i> {n.label}<small>{clusters?`${clusters.members.get(n.id)?.length} records`:n.kind} / {n.state} · {n.group ?? ''}</small></button>{/each}
        {#if matches.length>limit}<button onclick={()=>limit+=40}>Show more</button>{/if}
      {/if}
    </div>
  </div>
  <footer>
    {#each preset.materials ?? [] as rule}
      <span style:color={rule.color}>◆ {rule.kind ?? 'any kind'} / {rule.state ?? 'any state'} · {rule.scale}×</span>
    {/each}
    {#if preset.experience.palette}
      {#each ['running','active','queued','waiting','blocked','failed'] as state}
        <span style:color={color({id:'',kind:'work',label:'',state})}>◆ {state}</span>
      {/each}
    {:else}
      <span>◆ Running / active</span><span>◆ Queued / waiting</span><span>◆ Blocked / failed / cancelled</span>
    {/if}
    <span style:color="#bc9cff">◆ Project / intent</span><span style:color="#73bddd">◆ Other</span>
  </footer>
  <p>{mode==='Workers'?'One reference per project and worker. Status reflects visible attempts, not a heartbeat.':mode==='Dependencies'?'Dependencies run from prerequisite to dependent work.':'The network links intents, work, dependencies, attempts and assigned workers.'} Rings mark observed changes. Replay steps through up to 24 reads at one per second. Monitoring continues during replay. {spatial?'Drag to rotate. Shift-drag to pan.':'Drag to pan.'}</p>
</section>

<style>
  .deck {
    --stroke: #263e50;
    --mint: #74f6d2;
    --muted: #a5bdcf;
    --gutter: clamp(.75rem, 1.5vw, 1.125rem);
    color-scheme: dark;
    color: #dbeaf6;
    background: #091521;
    border: 1px solid #354f63;
    border-radius: .75rem;
    overflow: hidden;
    overflow-wrap: anywhere;
    font: .8125rem/1.5 var(--font-sans, system-ui);
    font-variant-numeric: tabular-nums;
    box-shadow: 0 14px 38px #01091126;
  }
  .expanded {
    position: fixed;
    inset: 0;
    z-index: 1000;
    overflow: auto;
    overscroll-behavior: contain;
    border-radius: 0;
  }
  header, nav, footer, .timeline {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: .5rem;
    padding: .625rem var(--gutter);
    border-bottom: 1px solid var(--stroke);
  }
  header {
    background: linear-gradient(105deg, #12313d, #0e2030 52%, #102639);
    box-shadow: inset 0 1px #78ffe62b;
  }
  header strong, header span, .timeline, .metrics b, h3, small {
    font-family: var(--font-mono, monospace);
  }
  header strong { margin-right: auto; letter-spacing: .13em; color: #f1fdff; }
  header span { color: #c1d9e9; font-size: .75rem; margin-right: .4rem; }
  i { font-style: normal; color: var(--mint); }
  button, select, input {
    max-width: 100%;
    min-height: 2.125rem;
    color: #e0effb;
    background: #12283a;
    border: 1px solid #486478;
    padding: .375rem .75rem;
    border-radius: .375rem;
    font: 550 .8125rem/1.4 var(--font-sans, system-ui);
    cursor: pointer;
    overflow-wrap: anywhere;
  }
  nav button { background: transparent; border-color: transparent; color: #b4cbdd; }
  nav select:first-of-type { margin-left: auto; }
  nav select { max-width: min(100%, 17rem); text-overflow: ellipsis; }
  button:enabled:hover, select:hover, input[type='search']:hover {
    background: #19394d;
    border-color: #7196ac;
    color: #fff;
  }
  button[aria-pressed='true'], button[aria-pressed='true']:hover {
    color: var(--mint);
    background: #113b39;
    border-color: #46bca2;
    font-weight: 700;
    box-shadow: inset 0 -2px currentColor;
  }
  button:disabled { cursor: default; color: #91a6b6; background: #0c1d2b; border-color: var(--stroke); }
  .deck :is(button, input, select, summary):focus-visible {
    outline: 2px solid #a1ecff;
    outline-offset: 2px;
    box-shadow: none;
  }
  .timeline { background: #0c1d2b; color: var(--muted); font-size: .75rem; }
  .timeline strong { margin-right: auto; color: #c4ffef; }
  .timeline input {
    flex: 1 1 8rem;
    min-width: 5rem;
    margin: 0 .25rem;
    padding: 0;
    border: 0;
    background: transparent;
    accent-color: var(--mint);
  }
  .metrics {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(9rem, 100%), 1fr));
    gap: 1px;
    background: var(--stroke);
    border-bottom: 1px solid var(--stroke);
  }
  .metrics span {
    display: flex;
    align-items: center;
    gap: .625rem;
    padding: .75rem var(--gutter);
    background: linear-gradient(#102434, #0b1c2b);
    font-size: .75rem;
    line-height: 1.3;
    color: #b7cede;
  }
  .metrics b { font-size: 1.25rem; line-height: 1.15; color: #f2faff; letter-spacing: -.04em; }
  .display {
    display: grid;
    grid-template-columns: minmax(0, 1fr) clamp(16rem, 27%, 23rem);
    grid-template-rows: minmax(0, 1fr);
    height: clamp(26rem, 59vh, 55rem);
  }
  .stage { background: #06121e; }
  .stage p { display: grid; place-items: center; height: 100%; padding: 1rem; color: var(--muted); }
  .inspector {
    border-left: 1px solid var(--stroke);
    background: #0b1926;
    overflow: auto;
    padding: .875rem;
    scrollbar-color: #49687c #0b1926;
  }
  input[type='search'] { width: 100%; background: #06111c; cursor: text; font-weight: 400; }
  input::placeholder { color: var(--muted); }
  .inspector p { margin: .625rem 0; color: #bed1df; }
  .inspector button:not(.row) { margin-block: .25rem; }
  h2 { font-size: 1.125rem; margin-top: .75rem; color: #f3fbff; }
  h3 {
    margin: 1rem 0 .25rem;
    padding-bottom: .5rem;
    border-bottom: 1px solid #365369;
    color: #b3d5e9;
    font-size: .75rem;
    letter-spacing: .08em;
    text-transform: uppercase;
  }
  .row {
    display: block;
    width: 100%;
    text-align: left;
    background: transparent;
    border: 0;
    border-bottom: 1px solid var(--stroke);
    border-radius: 0;
    padding: .625rem .5rem;
  }
  .row:enabled:hover { box-shadow: inset 2px 0 var(--mint); }
  small { display: block; margin-top: .2rem; color: var(--muted); font-size: .75rem; font-weight: 400; }
  footer { color: #87cce9; gap: .35rem 1rem; border-top: 1px solid var(--stroke); font-size: .75rem; }
  footer span:first-child { color: #54ffca; }
  footer span:nth-child(2), .deck > details { color: #ffc471; }
  footer span:nth-child(3), .deck > p[role='alert'] { color: #ff968d; }
  footer span:nth-child(4) { color: #c7abff; }
  .deck > p { padding: .7rem var(--gutter); color: var(--muted); font-size: .75rem; }
  .deck > details, .deck > p[role='alert'] { background: #241e21; border-bottom: 1px solid var(--stroke); }
  .deck > details { padding: .25rem var(--gutter); }
  details p { margin: .5rem 0; }
  summary { padding-block: .5rem; cursor: pointer; font-weight: 600; }
  summary:hover { text-decoration: underline; }
  @media (min-width: 48.01rem) {
    .expanded { display: flex; flex-direction: column; }
    .expanded > * { flex-shrink: 0; }
    .expanded .display { flex: 1 0 25rem; }
  }
  @media (max-width: 48rem) {
    .display { grid-template-columns: 100%; grid-template-rows: clamp(22rem, 52vh, 32rem) auto; height: auto; }
    .inspector { height: 20rem; border-left: 0; border-top: 1px solid var(--stroke); }
    nav select:first-of-type { margin-left: 0; }
    nav select { flex: 1 1 10rem; max-width: 100%; min-width: 0; }
    .metrics { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .metrics span { padding-block: .5rem; }
    .metrics span:last-child:nth-child(odd) { grid-column: 1 / -1; }
  }
  @media (max-width: 36rem) {
    header strong { width: 100%; }
    header span { flex-basis: 100%; }
    header button, nav button { flex-grow: 1; padding-inline: .5rem; }
    .timeline input { flex-basis: 100%; }
    input[type='search'], select { font-size: 1rem; }
  }
  @media (pointer: coarse) {
    button, select, input, summary { min-height: 2.75rem; }
  }
  @media (forced-colors: active) {
    button[aria-pressed='true'] { border: 3px double ButtonText; }
  }
</style>
