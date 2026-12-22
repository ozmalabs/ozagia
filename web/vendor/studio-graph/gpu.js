const layers = new WeakMap();
const cache = new WeakMap();
export function gpuStats(canvas) { const l = layers.get(canvas); return l ? { uploads: l.uploads, partial: l.partial, bytes: l.bytes } : { uploads: 0, partial: 0, bytes: 0 }; }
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
    uniform vec2 cameraScale;
    uniform vec2 cameraOffset;
    uniform float radiusScale;
    uniform float pixelRatio;
    uniform float radiusMax;
    out vec4 color;
    void main(){gl_Position=vec4(position*cameraScale+cameraOffset,0.,1.);
      float radius=clamp(abs(diameter)*radiusScale,1.6,radiusMax);
      gl_PointSize=(radius+(diameter<0.?5.:0.))*2.*pixelRatio;color=tint;}`);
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
    const nodes = gl.createBuffer(), links = gl.createBuffer();
    if (!nodes || !links) {
        if (nodes)
            gl.deleteBuffer(nodes);
        if (links)
            gl.deleteBuffer(links);
        gl.deleteProgram(program);
        return null;
    }
    const lost = (event) => { event.preventDefault(); releaseGpu(canvas); };
    canvas.addEventListener('webglcontextlost', lost);
    return { gl, program, nodes, links, lost, nodeData: null, linkData: null, uploads: 0, partial: 0, bytes: 0 };
}
function put(layer, buffer, old, data, key) {
    const gl = layer.gl;
    gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
    if (old && old.length === data.length) {
        let first = data.length, last = -1;
        for (let i = 0; i < data.length; i++)
            if (old[i] !== data[i]) {
                first = Math.min(first, i);
                last = i;
            }
        if (last >= first) {
            gl.bufferSubData(gl.ARRAY_BUFFER, first * 4, data.subarray(first, last + 1));
            layer.partial++;
            layer.bytes += (last - first + 1) * 4;
        }
    }
    else {
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
        layer.uploads++;
        layer.bytes += data.byteLength;
    }
    layer[key] = data;
}
/** Returns visible marks, or null to request a complete Canvas redraw.
 * Supply a version to reuse immutable scene geometry; increment for in-place
 * changes to geometry, highlight membership or callback-produced colors. */
export function paintGpu(canvas, scene, options, edges = false, version) {
    try {
        const box = canvas.getBoundingClientRect(), ratio = Math.min(globalThis.devicePixelRatio || 1, 2);
        if (!box.width || !box.height)
            return null;
        const geometry = gpuGeometry(canvas, scene, options);
        const vertexCount = edges && options.style !== 'tiles' ? scene.links.length * (options.style === 'paths' ? 36 : 32) : 0;
        if (vertexCount > 1_000_000)
            return null;
        // Preserve the exact CSS palette via Canvas when a preset uses other color forms.
        if (geometry.some(g => !/^#[\da-f]{6}$/i.test(g.color)))
            return null;
        const layer = layers.get(canvas) ?? createLayer(canvas);
        if (!layer || layer.gl.isContextLost())
            return null;
        layers.set(canvas, layer);
        const { gl, program, nodes, links } = layer;
        const prev = cache.get(layer);
        const reusable = version !== undefined && prev?.version === version && prev.scene === scene && prev.style === options.style &&
            prev.width === box.width && prev.height === box.height && prev.selected === options.selected && prev.highlight === options.highlight &&
            prev.color === options.color && prev.linkColor === options.linkColor && prev.edges === edges;
        const scale = Math.min(box.width / scene.width, box.height / scene.height);
        if (!reusable) {
            cache.delete(layer);
            const edgeData = new Float32Array(vertexCount * 7);
            if (vertexCount)
                gpuEdgeGeometry(canvas, scene, { ...options, camera: { zoom: 1, x: 0, y: 0 } }, edgeData);
            const glow = options.style === 'stars' && scene.marks.length < 1500;
            const data = new Float32Array(scene.marks.length * (glow ? 14 : 7));
            const near = new Set([options.selected]);
            if (options.selected && options.style !== 'tiles')
                for (const { edge } of scene.links) {
                    if (edge.source === options.selected)
                        near.add(edge.target);
                    if (edge.target === options.selected)
                        near.add(edge.source);
                }
            let i = 0;
            for (const m of scene.marks) {
                const tint = options.color(m.node);
                if (!/^#[\da-f]{6}$/i.test(tint))
                    return null;
                const rgb = parseInt(tint.slice(1), 16);
                const alpha = options.selected === m.node.id || options.highlight?.has(m.node.id) ? 1 :
                    options.highlight || (options.selected && !near.has(m.node.id)) ? .22 : 1;
                const push = (radius, a) => {
                    data[i++] = (m.x - scene.width / 2) * scale * 2 / box.width;
                    data[i++] = (scene.height / 2 - m.y) * scale * 2 / box.height;
                    data[i++] = (rgb >> 16) / 255;
                    data[i++] = ((rgb >> 8) & 255) / 255;
                    data[i++] = (rgb & 255) / 255;
                    data[i++] = a;
                    data[i++] = radius;
                };
                if (glow)
                    push(-m.r, alpha * .12);
                push(m.r, alpha);
            }
            if (vertexCount)
                put(layer, links, layer.linkData, edgeData, 'linkData');
            put(layer, nodes, layer.nodeData, data, 'nodeData');
            cache.set(layer, { scene, style: options.style, width: box.width, height: box.height, selected: options.selected, highlight: options.highlight, color: options.color, linkColor: options.linkColor, edges, version });
        }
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
        gl.uniform1f(gl.getUniformLocation(program, 'radiusScale'), scale * options.camera.zoom);
        gl.uniform1f(gl.getUniformLocation(program, 'pixelRatio'), ratio);
        gl.uniform1f(gl.getUniformLocation(program, 'radiusMax'), options.style === 'tiles' ? 22 : 10);
        const bind = (buffer) => {
            gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
            for (const [index, count, offset] of [[0, 2, 0], [1, 4, 8], [2, 1, 24]]) {
                gl.enableVertexAttribArray(index);
                gl.vertexAttribPointer(index, count, gl.FLOAT, false, 28, offset);
            }
        };
        gl.uniform2f(gl.getUniformLocation(program, 'cameraScale'), options.camera.zoom, options.camera.zoom);
        gl.uniform2f(gl.getUniformLocation(program, 'cameraOffset'), 2 * options.camera.x / box.width, -2 * options.camera.y / box.height);
        if (vertexCount) {
            gl.uniform1i(gl.getUniformLocation(program, 'tile'), 1);
            bind(links);
            gl.drawArrays(gl.LINES, 0, vertexCount);
        }
        gl.uniform1i(gl.getUniformLocation(program, 'tile'), options.style === 'tiles' ? 1 : 0);
        bind(nodes);
        gl.drawArrays(gl.POINTS, 0, layer.nodeData.length / 7);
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
    layer.gl.deleteBuffer(layer.nodes);
    layer.gl.deleteBuffer(layer.links);
    layer.gl.deleteProgram(layer.program);
    layers.delete(canvas);
}
