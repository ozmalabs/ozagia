<script lang="ts">
  import { paint, type Mark, type Paint, type Scene } from '../lib/graph-programs';
  let { scene, style, color, linkColor, selected, highlight, changed, onselect }: {
    linkColor?: Paint['linkColor'];
    scene: Scene; style: Paint['style']; color: Paint['color']; selected: string;
    highlight?: Set<string>; changed: Set<string>; onselect: (id: string) => void;
  } = $props();
  let canvas: HTMLCanvasElement;
  let camera = $state({zoom:1,x:0,y:0});
  let positions: Mark[] = [];
  let drag: {x:number;y:number;dx:number;dy:number} | undefined;
  let hover = $state('');
  let pulse = $state(0);
  let width = $state(0), height = $state(0);
  $effect(() => {
    if (!changed.size || window.matchMedia('(prefers-reduced-motion: reduce)').matches) { pulse = 0; return; }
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
    if (width && height) positions = paint(canvas, scene, {camera,style,color,linkColor,selected,highlight,changed,pulse});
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
  }
</script>

<div class="surface" bind:clientWidth={width} bind:clientHeight={height}>
  <canvas bind:this={canvas} aria-label={`Graph of ${scene.marks.length} nodes. Use the records list to inspect a node.`}
    onpointerdown={e => {canvas.setPointerCapture(e.pointerId); drag={x:e.clientX,y:e.clientY,dx:camera.x,dy:camera.y};}}
    onpointermove={e => {
      if (drag) {camera.x=drag.dx+e.clientX-drag.x; camera.y=drag.dy+e.clientY-drag.y;}
      else hover=hit(e)?.label ?? '';
    }}
    onpointerup={e => {if (drag && Math.hypot(e.clientX-drag.x,e.clientY-drag.y)<5) onselect(hit(e)?.id ?? ''); drag=undefined;}}
    onpointercancel={() => drag=undefined} onpointerleave={() => hover=''}></canvas>
  <div class="tools">
    <button aria-label="Zoom out" onclick={() => zoom(.67)}>−</button>
    <button onclick={() => camera={zoom:1,x:0,y:0}}>Fit</button>
    <button aria-label="Zoom in" onclick={() => zoom(1.5)}>+</button>
  </div>
  {#if hover}<span>{hover}</span>{/if}
</div>

<style>
  .surface{position:relative;height:100%;min-height:22rem;overflow:hidden;background:radial-gradient(ellipse at center,#14334766,transparent 72%),radial-gradient(#24506980 1px,transparent 1px) 0 0/24px 24px,#040d16}
  canvas{display:block;height:100%;width:100%;touch-action:none;cursor:crosshair}
  .tools,span{position:absolute;bottom:.8rem;display:flex;background:#081a29ea;border:1px solid #284354;border-radius:5px}
  .tools{right:.8rem}span{left:.8rem;max-width:55%;display:block;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;padding:.45rem;pointer-events:none}
  button{background:none;border:none;color:#dcf9ff;font:inherit;min-width:2.2rem;padding:.5rem;cursor:pointer}button:hover{background:#183b4e}
</style>
