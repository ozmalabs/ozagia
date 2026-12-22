<script lang="ts">
  import { onMount } from 'svelte';
  import { paint, type Mark, type Paint, type Scene } from '../lib/graph-programs';
  let { scene, style, color, linkColor, selected, highlight, changed, links, observation, onselect, onzoom, onrotate }: {
    onzoom?: (value:number) => void;
    onrotate?: (dx:number,dy:number) => void;
    observation?: number;
    links?: Set<string>;
    linkColor?: Paint['linkColor'];
    scene: Scene; style: Paint['style']; color: Paint['color']; selected: string;
    highlight?: Set<string>; changed: Set<string>; onselect: (id: string) => void;
  } = $props();
  let canvas: HTMLCanvasElement;
  let camera = $state({zoom:1,x:0,y:0});
  let positions: Mark[] = [];
  let drag: {x:number;y:number;dx:number;dy:number} | undefined;
  let last = {x:0,y:0};
  let hover = $state('');
  let pulse = $state(0);
  let width = $state(0), height = $state(0);
  let lastObservation: number | undefined;
  onMount(()=>{ onzoom?.(1); });
  $effect(() => {
    const previous = lastObservation;
    lastObservation = observation;
    if (previous===undefined || observation===undefined || observation<=previous || !changed.size || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { pulse = 0; return; }
    const start = performance.now();
    let frame: number;
    function step(now:number) {
      pulse = Math.max(0,1-(now-start)/1100);
      if (pulse > 0) frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step);
    return () => cancelAnimationFrame(frame);
  });
  $effect(() => {
    if (width && height) positions = paint(canvas, scene, {camera,style,color,linkColor,selected,highlight,changed,pulse,newLinks:links});
  });
  function hit(e: PointerEvent) {
    const box = canvas.getBoundingClientRect();
    let nearest: Mark | undefined, distance = Infinity;
    for (const m of positions) {
      const d = Math.hypot(e.clientX-box.left-m.x,e.clientY-box.top-m.y);
      if (d < distance && d <= Math.max(10,m.r*1.3)) { distance=d; nearest=m; }
    }
    return nearest?.node;
  }
  function zoom(factor:number) {
    const z = Math.min(128, Math.max(1, camera.zoom*factor));
    camera = {zoom:z,x:camera.x*z/camera.zoom,y:camera.y*z/camera.zoom};
    onzoom?.(z);
  }
</script>

<div class="surface" bind:clientWidth={width} bind:clientHeight={height}>
  <canvas bind:this={canvas} aria-label={`Graph of ${scene.marks.length} nodes. Use the records list to inspect a node.`}
    onpointerdown={e => {canvas.setPointerCapture(e.pointerId); last={x:e.clientX,y:e.clientY}; drag={...last,dx:camera.x,dy:camera.y};}}
    onpointermove={e => {
      if (drag && onrotate && !e.shiftKey) {onrotate((e.clientX-last.x)*.009,(e.clientY-last.y)*.009);last={x:e.clientX,y:e.clientY};}
      else if (drag) {camera.x=drag.dx+e.clientX-drag.x; camera.y=drag.dy+e.clientY-drag.y;}
      else hover=hit(e)?.label ?? '';
    }}
    onpointerup={e => {if (drag && Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<5) onselect(hit(e)?.id ?? ''); drag=undefined;}}
    onpointercancel={() => drag=undefined} onpointerleave={() => hover=''}></canvas>
  <div class="tools">
    <button aria-label="Zoom out" onclick={() => zoom(.67)}>−</button>
    <button onclick={() => {camera={zoom:1,x:0,y:0};onzoom?.(1);}}>Fit</button>
    <button aria-label="Zoom in" onclick={() => zoom(1.5)}>+</button>
  </div>
  {#if hover}<span>{hover}</span>{/if}
</div>

<style>
  .surface {
    position: relative;
    height: 100%;
    min-height: 22rem;
    overflow: hidden;
    background:
      radial-gradient(circle, #7bbddd26 .8px, transparent 1px) center / 22px 22px,
      radial-gradient(ellipse at 50% 44%, #102a3a 0%, #091926 48%, #040c14 95%);
    color: #e5f6ff;
    font: 500 .8125rem/1.4 var(--font-mono, monospace);
  }
  canvas {
    display: block;
    height: 100%;
    width: 100%;
    touch-action: none;
    cursor: crosshair;
  }
  canvas:active { cursor: grabbing; }
  .tools, span {
    position: absolute;
    bottom: .75rem;
    background: #0d1f2ff5;
    border: 1px solid #436074;
    border-radius: .4rem;
    box-shadow: 0 4px 14px #0006;
  }
  .tools { right: .75rem; display: flex; }
  span {
    left: .75rem;
    max-width: calc(100% - 10rem);
    overflow: hidden;
    white-space: nowrap;
    text-overflow: ellipsis;
    padding: .5rem .65rem;
    pointer-events: none;
  }
  button {
    background: transparent;
    border: 0;
    color: inherit;
    font: inherit;
    min-width: 2.375rem;
    min-height: 2.375rem;
    padding: 0 .6rem;
    cursor: pointer;
  }
  button + button { border-left: 1px solid #334c60; }
  button[aria-label] { font-size: 1.125rem; }
  button:hover { background: #1c4052; color: #94ffe2; }
  button:focus-visible { outline: 2px solid #9feaff; outline-offset: -3px; box-shadow: none; }
  @media (pointer: coarse) {
    button { min-width: 2.75rem; min-height: 2.75rem; }
    span { max-width: calc(100% - 11rem); }
  }
</style>
