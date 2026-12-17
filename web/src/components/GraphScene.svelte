<script lang="ts">
  import { onMount } from 'svelte';

  let { nodes, edges, selectedId, onselect, centerId = '', activeIds = [], signals = {}, sceneLabel = 'Code constellation', alternative = 'node list' }: {
    nodes: { id: string; label: string }[];
    edges: { src: string; tgt: string }[];
    selectedId: string;
    onselect: (id: string) => void;
    centerId?: string;
    activeIds?: string[];
    signals?: Record<string, number>;
    sceneLabel?: string;
    alternative?: string;
  } = $props();

  let canvas: HTMLCanvasElement;
  let available = $state(true);
  let hovered = $state('');
  let draw: (() => void) | undefined;
  let points: { id: string; x: number; y: number }[] = [];
  const positions = $derived.by(() => {
    const ordered = [...nodes];
    const ids = new Set(ordered.map((node) => node.id));
    const center = centerId || selectedId;
    const selected = ordered.findIndex((node) => node.id === center);
    const neighbors = new Set<string>();
    if (selected >= 0) {
      for (const edge of edges) {
        if (edge.src === center && ids.has(edge.tgt)) neighbors.add(edge.tgt);
        if (edge.tgt === center && ids.has(edge.src)) neighbors.add(edge.src);
      }
      neighbors.delete(center);
    }
    let neighborIndex = 0;
    let outerIndex = 0;
    const outerCount = ordered.length - neighbors.size - Number(selected >= 0);
    return ordered.map((node, index) => {
      if (index === selected) return { id: node.id, x: 0, y: 0 };
      const near = neighbors.has(node.id);
      const angle = near ? -Math.PI / 2 + 2 * Math.PI * neighborIndex++ / neighbors.size : outerIndex * 2.39996;
      const spread = near ? 0 : Math.sqrt(++outerIndex / Math.max(outerCount, 1));
      const radius = near ? 0.43 : selected >= 0 ? 0.59 + 0.29 * spread : 0.86 * spread;
      return { id: node.id, x: Math.cos(angle) * radius, y: Math.sin(angle) * radius };
    });
  });
  const label = $derived(nodes.find((node) => node.id === hovered)?.label ?? '');

  $effect(() => {
    void positions;
    void edges;
    void selectedId;
    void hovered;
    void activeIds;
    void signals;
    draw?.();
  });

  onMount(() => {
    const gl = canvas.getContext('webgl', { alpha: true, antialias: true });
    if (!gl) {
      available = false;
      return;
    }

    function compile(type: number, source: string) {
      const shader = gl!.createShader(type);
      if (!shader) return null;
      gl!.shaderSource(shader, source);
      gl!.compileShader(shader);
      if (gl!.getShaderParameter(shader, gl!.COMPILE_STATUS)) return shader;
      gl!.deleteShader(shader);
      return null;
    }

    const vertex = compile(gl.VERTEX_SHADER, `
      attribute vec4 point;
      attribute float signal;
      uniform vec2 aspect;
      uniform float pixelRatio;
      varying float emphasis;
      varying float along;
      varying float burst;
      void main() {
        gl_Position = vec4(point.xy * aspect, 0.0, 1.0);
        gl_PointSize = (8.0 + point.z * 16.0) * pixelRatio;
        emphasis = point.z;
        along = point.w;
        burst = signal;
      }`);
    const fragment = compile(gl.FRAGMENT_SHADER, `
      precision mediump float;
      uniform bool dots;
      uniform float pulse;
      uniform float flow;
      varying float emphasis;
      varying float along;
      varying float burst;
      void main() {
        vec3 color = mix(vec3(.22,.64,.95), vec3(.54,1.,.95), emphasis);
        if (!dots) {
          float packet = step(0.0, burst) * (1.0 - smoothstep(.02, .18, abs(along - burst)));
          float drift = step(0.0, along) * (1.0 - smoothstep(.02, .15, abs(along - flow)));
          gl_FragColor = vec4(mix(color, vec3(.86, 1., .93), packet), .09 + emphasis * .36 + drift * .22 + packet * .55);
          return;
        }
        float r = length(gl_PointCoord - .5) * 2.0;
        float core = 1.0 - smoothstep(.14, .32, r);
        float halo = pow(max(1.0 - r, 0.0), 2.5);
        float ring = (1.0 - smoothstep(.02, .1, abs(r - .48 - .24 * pulse))) * emphasis;
        gl_FragColor = vec4(mix(color, vec3(.92,1.,1.), core), core + halo * .8 + ring * .45);
      }`);
    const program = gl.createProgram();
    const buffer = gl.createBuffer();

    function release() {
      gl!.deleteBuffer(buffer);
      gl!.deleteProgram(program);
      gl!.deleteShader(vertex);
      gl!.deleteShader(fragment);
    }

    if (!vertex || !fragment || !program || !buffer) {
      release();
      available = false;
      return;
    }
    gl.attachShader(program, vertex);
    gl.attachShader(program, fragment);
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
      release();
      available = false;
      return;
    }
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    const point = gl.getAttribLocation(program, 'point');
    const signal = gl.getAttribLocation(program, 'signal');
    gl.enableVertexAttribArray(point);
    gl.enableVertexAttribArray(signal);
    gl.vertexAttribPointer(point, 4, gl.FLOAT, false, 20, 0);
    gl.vertexAttribPointer(signal, 1, gl.FLOAT, false, 20, 16);
    const aspect = gl.getUniformLocation(program, 'aspect');
    const pixelRatio = gl.getUniformLocation(program, 'pixelRatio');
    const dots = gl.getUniformLocation(program, 'dots');
    const pulse = gl.getUniformLocation(program, 'pulse');
    const flow = gl.getUniformLocation(program, 'flow');
    gl.enable(gl.BLEND);
    gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA);

    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    let frame = 0;
    let visible = false;
    let previous = new Map<string, { x: number; y: number }>();
    let target = positions;
    let start = performance.now();

    function render(time: number) {
      frame = 0;
      if (!visible || document.hidden || !available) return;
      const context = gl!;
      if (target !== positions) {
        previous = new Map(points.map((node) => [node.id, node]));
        target = positions;
        start = time;
      }
      const mix = reduced.matches ? 1 : 1 - (1 - Math.min((time - start) / 600, 1)) ** 3;
      points = target.map((node) => {
        const from = previous.get(node.id) ?? { x: node.x * .72, y: node.y * .72 };
        return { id: node.id, x: from.x + (node.x - from.x) * mix, y: from.y + (node.y - from.y) * mix };
      });
      const byId = new Map(points.map((node) => [node.id, node]));
      const focused = hovered || selectedId;
      const active = new Set(activeIds);
      const lines: number[] = [];
      const neighbors = new Set<string>();
      for (const edge of edges) {
        const from = byId.get(edge.src);
        const to = byId.get(edge.tgt);
        if (!from || !to) continue;
        const lit = from.id === focused || to.id === focused || active.has(to.id);
        if (lit) { neighbors.add(from.id); neighbors.add(to.id); }
        const streaming = !reduced.matches && active.has(to.id);
        const reportedAt = signals[to.id];
        const age = reportedAt === undefined ? Infinity : (time - reportedAt) / 850;
        const burst = streaming && age >= 0 && age < 1.2 ? age : -1;
        lines.push(from.x, from.y, Number(lit), streaming ? 0 : -1, burst,
          to.x, to.y, Number(lit), streaming ? 1 : -1, burst);
      }
      const stars = points.flatMap((node) => [node.x, node.y,
        node.id === focused || active.has(node.id) ? 1 : neighbors.has(node.id) ? 0.45 : 0, -1, -1]);
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (!width || !height) return;
      const ratio = Math.min(devicePixelRatio || 1, 2);
      const w = Math.round(width * ratio);
      const h = Math.round(height * ratio);
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      context.viewport(0, 0, w, h);
      context.clear(context.COLOR_BUFFER_BIT);
      context.uniform2f(aspect, Math.min(1, height / width), Math.min(1, width / height));
      context.uniform1f(pixelRatio, ratio);
      context.uniform1f(pulse, reduced.matches ? 0.35 : (Math.sin(time / 650) + 1) / 2);
      context.uniform1f(flow, (time / 1800) % 1);
      context.uniform1i(dots, 0);
      context.bufferData(context.ARRAY_BUFFER, new Float32Array(lines), context.DYNAMIC_DRAW);
      context.drawArrays(context.LINES, 0, lines.length / 5);
      context.uniform1i(dots, 1);
      context.bufferData(context.ARRAY_BUFFER, new Float32Array(stars), context.DYNAMIC_DRAW);
      context.drawArrays(context.POINTS, 0, stars.length / 5);
      if (!reduced.matches && (mix < 1 || active.size)) schedule();
    }

    function schedule() {
      if (!frame && visible && !document.hidden && available) frame = requestAnimationFrame(render);
    }

    function lost() {
      available = false;
      cancelAnimationFrame(frame);
    }

    draw = schedule;
    const size = new ResizeObserver(schedule);
    size.observe(canvas);
    const visibility = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      schedule();
    });
    visibility.observe(canvas);
    reduced.addEventListener('change', schedule);
    document.addEventListener('visibilitychange', schedule);
    canvas.addEventListener('webglcontextlost', lost);
    return () => {
      cancelAnimationFrame(frame);
      size.disconnect();
      visibility.disconnect();
      reduced.removeEventListener('change', schedule);
      document.removeEventListener('visibilitychange', schedule);
      canvas.removeEventListener('webglcontextlost', lost);
      release();
    };
  });

  function hit(event: PointerEvent) {
    const bounds = canvas.getBoundingClientRect();
    const scale = Math.min(bounds.width, bounds.height) / 2;
    const x = event.clientX - bounds.left - bounds.width / 2;
    const y = bounds.height / 2 - (event.clientY - bounds.top);
    let nearest = '';
    let distance = 15;
    for (const node of points) {
      const offset = Math.hypot(x - node.x * scale, y - node.y * scale);
      if (offset < distance) { nearest = node.id; distance = offset; }
    }
    return nearest;
  }

  function pick(event: PointerEvent) {
    const id = hit(event);
    if (id) onselect(id);
  }
</script>

<figure>
  <canvas bind:this={canvas} hidden={!available} class:pointing={!!hovered} aria-hidden="true"
    onpointermove={(event) => (hovered = hit(event))} onpointerleave={() => (hovered = '')} onpointerup={pick}></canvas>
  {#if available}
    <div class="label" aria-hidden="true">{label || sceneLabel}</div>
    <figcaption>Select a point to inspect it, or use the {alternative} below.</figcaption>
  {:else}
    <figcaption>WebGL visualization is unavailable. Explore the same graph using the {alternative} below.</figcaption>
  {/if}
</figure>

<style>
  figure { position: relative; margin: var(--space-4) 0; }
  canvas {
    width: 100%; height: var(--graph-height, clamp(17rem, 44vw, 30rem)); border-radius: var(--radius-md);
    background: radial-gradient(ellipse at 50% 45%, #173450, #091927 58%, #060f1c);
  }
  canvas.pointing { cursor: pointer; }
  .label { position: absolute; pointer-events: none; top: 1rem; left: 1rem; right: 1rem; color: #bfeeff; letter-spacing: .08em; font-size: var(--text-sm); }
  figcaption { color: var(--color-text-muted); font-size: var(--text-sm); }
</style>
