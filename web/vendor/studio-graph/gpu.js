const layers = new WeakMap();
/** The companion Canvas layer handles text, edges, rings and hit testing. */
export function gpuGeometry(canvas, scene, options) {
    const { width, height } = canvas.getBoundingClientRect();
    const { camera, style, highlight, selected } = options;
    const scale = Math.min(width / scene.width, height / scene.height) * camera.zoom;
    const near = new Set([selected]);
    if (selected && style !== 'tiles')
        for (const { edge } of scene.links) {
            if (edge.source === selected)
                near.add(edge.target);
            if (edge.target === selected)
                near.add(edge.source);
        }
    return scene.marks.map(m => ({ node: m.node,
        x: (m.x - scene.width / 2) * scale + width / 2 + camera.x,
        y: (m.y - scene.height / 2) * scale + height / 2 + camera.y,
        r: Math.max(1.6, Math.min(style === 'tiles' ? 22 : 10, m.r * scale))
    })).filter(m => m.x >= -30 && m.x <= width + 30 && m.y >= -30 && m.y <= height + 30).map(mark => ({
        mark, color: options.color(mark.node),
        alpha: selected === mark.node.id || highlight?.has(mark.node.id) ? 1 :
            highlight || (selected && !near.has(mark.node.id)) ? 0.22 : 1
    }));
}
/** Batched line vertices in CSS-pixel coordinates; tiles intentionally have no edges. */
export function gpuEdgeGeometry(canvas, scene, options, packed) {
    const { width, height } = canvas.getBoundingClientRect();
    if (options.style === 'tiles' || !width || !height)
        return [];
    if (scene.links.length * (options.style === 'paths' ? 36 : 32) > 1_000_000)
        throw new RangeError('GPU link budget exceeded');
    const scale = Math.min(width / scene.width, height / scene.height) * options.camera.zoom;
    const positions = new Map(scene.marks.map(m => [m.node.id, { node: m.node,
            x: (m.x - scene.width / 2) * scale + width / 2 + options.camera.x,
            y: (m.y - scene.height / 2) * scale + height / 2 + options.camera.y,
            r: Math.max(1.6, Math.min(10, m.r * scale)) }]));
    const vertices = [];
    let cursor = 0;
    const emit = (x, y, rgb, alpha) => {
        const data = packed;
        data[cursor++] = x / width * 2 - 1;
        data[cursor++] = 1 - y / height * 2;
        data[cursor++] = (rgb >> 16) / 255;
        data[cursor++] = ((rgb >> 8) & 255) / 255;
        data[cursor++] = (rgb & 255) / 255;
        data[cursor++] = alpha;
        data[cursor++] = 1;
    };
    let rgb = 0;
    const segment = (a, b, color, alpha, lineWidth) => {
        if (packed) {
            emit(a.x, a.y, rgb, alpha);
            emit(b.x, b.y, rgb, alpha);
            return;
        }
        vertices.push({ x: a.x, y: a.y, color, alpha, width: lineWidth }, { x: b.x, y: b.y, color, alpha, width: lineWidth });
    };
    for (const { from, to, edge } of scene.links) {
        const a = positions.get(from.node.id), b = positions.get(to.node.id);
        if (!a || !b)
            continue;
        const focus = options.selected === a.node.id || options.selected === b.node.id;
        const tint = focus ? '#efffff' : options.linkColor?.(edge.kind, b.node) ?? options.color(b.node);
        if (packed) {
            if (!/^#[\da-f]{6}$/i.test(tint))
                throw new Error('Unsupported GPU link color');
            rgb = parseInt(tint.slice(1), 16);
        }
        const alpha = focus ? 1 : options.selected ? .09 : options.style === 'stars' ? .36 : .65;
        const n = 16, points = [];
        for (let i = 0; i <= n; i++) {
            const t = i / n, u = 1 - t;
            if (options.style === 'stars') {
                const c = { x: (a.x + b.x) / 2 + (b.y - a.y) * .16, y: (a.y + b.y) / 2 - (b.x - a.x) * .16 };
                points.push({ x: u * u * a.x + 2 * u * t * c.x + t * t * b.x, y: u * u * a.y + 2 * u * t * c.y + t * t * b.y });
            }
            else {
                const mx = (a.x + b.x) / 2;
                points.push({ x: u * u * u * a.x + 3 * u * u * t * mx + 3 * u * t * t * mx + t * t * t * b.x, y: u * u * u * a.y + 3 * u * u * t * a.y + 3 * u * t * t * b.y + t * t * t * b.y });
            }
        }
        for (let i = 0; i < n; i++)
            segment(points[i], points[i + 1], tint, alpha, focus ? 1.8 : .85);
        if (options.style === 'paths') {
            const sign = Math.sign(b.x - a.x) || 1;
            segment({ x: b.x - sign * (b.r + 6), y: b.y - 3 }, { x: b.x - sign * b.r, y: b.y }, tint, alpha, focus ? 1.8 : .85);
            segment({ x: b.x - sign * b.r, y: b.y }, { x: b.x - sign * (b.r + 6), y: b.y + 3 }, tint, alpha, focus ? 1.8 : .85);
        }
    }
    return vertices;
}
function createLayer(canvas) {
    const gl = canvas.getContext('webgl2', { alpha: true, antialias: false });
    if (!gl || gl.isContextLost())
        return null;
    const program = gl.createProgram();
    if (!program)
        return null;
    function attach(type, source) {
        const shader = gl.createShader(type);
        if (!shader)
            return false;
        gl.shaderSource(shader, source);
        gl.compileShader(shader);
        gl.attachShader(program, shader);
        gl.deleteShader(shader);
        return true;
    }
    const vertex = attach(gl.VERTEX_SHADER, `#version 300 es
    layout(location=0) in vec2 position;
    layout(location=1) in vec4 tint;
    layout(location=2) in float diameter;
    out vec4 color;
    void main(){gl_Position=vec4(position,0.,1.);gl_PointSize=diameter;color=tint;}`);
    const fragment = attach(gl.FRAGMENT_SHADER, `#version 300 es
    precision mediump float;
    in vec4 color;
    uniform bool tile;
    out vec4 pixel;
    void main(){
      if(tile){pixel=vec4(color.rgb*color.a,color.a);return;}
      float d=length(gl_PointCoord*2.-1.);
      float aa=fwidth(d);
      float alpha=color.a*(1.-smoothstep(1.-aa,1.,d));
      pixel=vec4(color.rgb*alpha,alpha);
    }`);
    gl.linkProgram(program);
    if (!vertex || !fragment || !gl.getProgramParameter(program, gl.LINK_STATUS)) {
        gl.deleteProgram(program);
        return null;
    }
    const buffer = gl.createBuffer();
    if (!buffer) {
        gl.deleteProgram(program);
        return null;
    }
    const lost = (event) => { event.preventDefault(); releaseGpu(canvas); };
    canvas.addEventListener('webglcontextlost', lost);
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    for (const [index, count, offset] of [[0, 2, 0], [1, 4, 8], [2, 1, 24]]) {
        gl.enableVertexAttribArray(index);
        gl.vertexAttribPointer(index, count, gl.FLOAT, false, 28, offset);
    }
    return { gl, program, buffer, lost };
}
/** Returns visible marks, or null to request a complete Canvas redraw. */
export function paintGpu(canvas, scene, options, edges = false) {
    try {
        const box = canvas.getBoundingClientRect(), ratio = Math.min(globalThis.devicePixelRatio || 1, 2);
        if (!box.width || !box.height)
            return null;
        const geometry = gpuGeometry(canvas, scene, options);
        const vertexCount = edges && options.style !== 'tiles' ? scene.links.length * (options.style === 'paths' ? 36 : 32) : 0;
        if (vertexCount > 1_000_000)
            return null;
        const edgeData = new Float32Array(vertexCount * 7);
        if (vertexCount)
            gpuEdgeGeometry(canvas, scene, options, edgeData);
        // Preserve the exact CSS palette via Canvas when a preset uses other color forms.
        if (geometry.some(g => !/^#[\da-f]{6}$/i.test(g.color)))
            return null;
        const layer = layers.get(canvas) ?? createLayer(canvas);
        if (!layer || layer.gl.isContextLost())
            return null;
        layers.set(canvas, layer);
        const { gl, program, buffer } = layer;
        const width = Math.round(box.width * ratio), height = Math.round(box.height * ratio);
        if (canvas.width !== width)
            canvas.width = width;
        if (canvas.height !== height)
            canvas.height = height;
        gl.viewport(0, 0, width, height);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.useProgram(program);
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        if (vertexCount) {
            gl.uniform1i(gl.getUniformLocation(program, 'tile'), 1);
            gl.bufferData(gl.ARRAY_BUFFER, edgeData, gl.DYNAMIC_DRAW);
            gl.drawArrays(gl.LINES, 0, vertexCount);
        }
        gl.uniform1i(gl.getUniformLocation(program, 'tile'), options.style === 'tiles' ? 1 : 0);
        const glow = options.style === 'stars' && scene.marks.length < 1500;
        const data = new Float32Array(geometry.length * (glow ? 14 : 7));
        let i = 0;
        for (const { mark: m, alpha, color } of geometry) {
            const rgb = parseInt(color.slice(1), 16);
            const push = (radius, a) => {
                data[i++] = m.x / box.width * 2 - 1;
                data[i++] = 1 - m.y / box.height * 2;
                data[i++] = (rgb >> 16) / 255;
                data[i++] = ((rgb >> 8) & 255) / 255;
                data[i++] = (rgb & 255) / 255;
                data[i++] = a;
                data[i++] = radius * 2 * ratio;
            };
            if (glow)
                push(m.r + 5, alpha * .12);
            push(m.r, alpha);
        }
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
        gl.drawArrays(gl.POINTS, 0, i / 7);
        return gl.getError() === gl.NO_ERROR ? geometry.map(g => g.mark) : null;
    }
    catch {
        return null;
    }
}
export function releaseGpu(canvas) {
    const layer = layers.get(canvas);
    if (!layer)
        return;
    canvas.removeEventListener('webglcontextlost', layer.lost);
    layer.gl.deleteBuffer(layer.buffer);
    layer.gl.deleteProgram(layer.program);
    layers.delete(canvas);
}
