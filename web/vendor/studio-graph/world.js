export function parseEnvironment(value) {
    if (value === undefined)
        return { background: '#03060b', light: 1, haze: 0 };
    if (!value || typeof value !== 'object' || Array.isArray(value))
        throw Error('environment');
    const v = value;
    if (Object.keys(v).sort().join(',') !== 'background,haze,light' || typeof v.background !== 'string' || !/^#[\da-f]{6}$/i.test(v.background) || typeof v.light !== 'number' || !Number.isFinite(v.light) || v.light < .2 || v.light > 2 || typeof v.haze !== 'number' || !Number.isFinite(v.haze) || v.haze < 0 || v.haze > 1)
        throw Error('environment');
    return { background: v.background, light: v.light, haze: v.haze };
}
function hash(id) { let h = 2166136261; for (let i = 0; i < id.length; i++)
    h = Math.imul(h ^ id.charCodeAt(i), 16777619); return h >>> 0; }
export function worldAnchor(id) {
    const h = hash(id), u = ((h & 65535) + .5) / 65536, v = (((h >>> 16) & 65535) + .5) / 65536;
    const y = 1 - 2 * u, a = v * Math.PI * 2, r = Math.sqrt(1 - y * y);
    return { x: r * Math.cos(a), y, z: r * Math.sin(a) };
}
const authored = new Map();
/** Invert the projection at constant camera depth; stop at the authored cube. */
export function dragAnchor(origin, dx, dy, width, height, zoom, angle) {
    const sy = Math.sin(angle.yaw), cy = Math.cos(angle.yaw), sp = Math.sin(angle.pitch), cp = Math.cos(angle.pitch);
    const depth = 3 + sp * origin.y + cp * (cy * origin.z - sy * origin.x);
    const scale = depth / (Math.min(width, height) * 1.32 * zoom);
    if (!Number.isFinite(scale) || scale <= 0 || !Number.isFinite(dx) || !Number.isFinite(dy))
        throw Error('Invalid drag');
    const delta = { x: (cy * dx - sy * sp * dy) * scale, y: -cp * dy * scale, z: (sy * dx + cy * sp * dy) * scale };
    let fraction = 1;
    for (const k of ['x', 'y', 'z'])
        if (delta[k])
            fraction = Math.min(fraction, (Math.sign(delta[k]) - origin[k]) / delta[k]);
    const move = (k) => Math.max(-1, Math.min(1, origin[k] + fraction * delta[k]));
    return { x: move('x'), y: move('y'), z: move('z') };
}
export function setWorldAnchor(id, position) {
    if (!id)
        throw Error('id');
    if (position === null) {
        authored.delete(id);
        return;
    }
    if (!position || ![position.x, position.y, position.z].every(n => Number.isFinite(n) && Math.abs(n) <= 1))
        throw Error('position');
    authored.set(id, { ...position });
}
function project(scene, width, height, camera, angle, anchors) {
    if (width <= 0 || height <= 0 || scene.width <= 0 || scene.height <= 0)
        return [];
    const sy = Math.sin(angle.yaw), cy = Math.cos(angle.yaw), sp = Math.sin(angle.pitch), cp = Math.cos(angle.pitch);
    const f = Math.min(width, height) * 1.32 * camera.zoom;
    const sorted = [...scene.marks].sort((a, b) => a.node.id < b.node.id ? -1 : a.node.id > b.node.id ? 1 : 0);
    return sorted.map(m => {
        const { x, y, z } = anchors?.get(m.node.id) ?? authored.get(m.node.id) ?? worldAnchor(m.node.id), rz = cy * z - sy * x;
        const depth = 3 + sp * y + cp * rz;
        return { node: m.node, depth, x: width / 2 + camera.x + (cy * x + sy * z) * f / depth,
            y: height / 2 + camera.y - (cp * y - sp * rz) * f / depth,
            r: Math.max(2, Math.min(22, m.r * f / depth / 180)) };
    }).sort((a, b) => b.depth - a.depth);
}
export function projectWorld(scene, width, height, camera, angle, environment, anchors) {
    if (environment !== undefined)
        parseEnvironment(environment);
    return project(scene, width, height, camera, angle, anchors).filter(m => m.x >= -m.r && m.y >= -m.r && m.x <= width + m.r && m.y <= height + m.r);
}
const vertex = `#version 300 es
layout(location=0) in vec2 corner;
layout(location=1) in vec3 center;
layout(location=2) in vec3 tint;
layout(location=3) in float radius;
layout(location=4) in float depth;
layout(location=5) in float emission;
uniform vec2 viewport;
out vec3 color;
out vec2 sphereXY;
out float sphereRadius;
out float sphereDepth;
out float rimEmission;
void main(){vec2 xy=corner*radius;gl_Position=vec4(center.xy+xy/viewport*2.,center.z,1.);color=tint;sphereXY=corner;sphereRadius=radius;sphereDepth=depth;rimEmission=emission;}`;
const fragment = `#version 300 es
precision highp float;
uniform float focal;
uniform float lightLevel;
uniform float haze;
uniform vec3 background;
in vec3 color;
in vec2 sphereXY;
in float sphereRadius;
in float sphereDepth;
in float rimEmission;
out vec4 pixel;
void main(){
  vec2 xy=sphereXY;
  float z2=1.-dot(xy,xy);if(z2<0.)discard;
  vec3 n=vec3(xy,sqrt(z2));
  gl_FragDepth=clamp(sphereDepth*(1.-sphereRadius*n.z/focal),0.,1.);
  vec3 light=normalize(vec3(-.5,.8,.85));
  float highlight=pow(max(dot(n,normalize(light+vec3(0.,0.,1.))),0.),24.);
  float rim=pow(1.-max(n.z,0.),3.);
  vec3 lit=color*(.25+.85*max(dot(n,light),0.))*lightLevel+vec3(.55*highlight)+color*rim*rimEmission;
  pixel=vec4(mix(lit,background,clamp(haze*gl_FragCoord.z,0.,1.)),1.);
}`;
const edgeVertex = `#version 300 es
layout(location=0) in vec3 p;
layout(location=1) in vec3 tint;
out vec3 edgeColor;
void main(){gl_Position=vec4(p,1.);edgeColor=tint;}`;
const edgeFragment = `#version 300 es
precision highp float;
in vec3 edgeColor;
out vec4 pixel;
void main(){pixel=vec4(edgeColor*.48,1.);}`;
const screen = `#version 300 es
out vec2 uv;
void main(){uv=vec2((gl_VertexID<<1)&2,gl_VertexID&2);gl_Position=vec4(uv*2.-1.,0.,1.);}`;
const post = `#version 300 es
precision highp float;
uniform sampler2D image;
in vec2 uv;
out vec4 pixel;
void main(){vec3 c=texture(image,uv).rgb;vec2 d=uv-.5;
  pixel=vec4((1.-exp(-1.7*c))*(1.-.65*dot(d,d)),1.);}`;
function initialize(canvas) {
    const gl = canvas.getContext('webgl2', { antialias: false });
    if (!gl || gl.isContextLost())
        return;
    const cleanup = [];
    const dispose = () => cleanup.forEach(fn => fn());
    try {
        const program = (vs, fs) => {
            const p = gl.createProgram();
            if (!p)
                throw Error('program');
            cleanup.push(() => gl.deleteProgram(p));
            for (const [type, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
                const shader = gl.createShader(type);
                if (!shader)
                    throw Error('shader');
                gl.shaderSource(shader, src);
                gl.compileShader(shader);
                gl.attachShader(p, shader);
                gl.deleteShader(shader);
            }
            gl.linkProgram(p);
            if (!gl.getProgramParameter(p, gl.LINK_STATUS))
                throw Error('link');
            return p;
        };
        const main = program(vertex, fragment), edges = program(edgeVertex, edgeFragment), finish = program(screen, post);
        const buffer = gl.createBuffer(), quad = gl.createBuffer(), texture = gl.createTexture(), fb = gl.createFramebuffer(), depth = gl.createRenderbuffer(), vao = gl.createVertexArray();
        cleanup.push(() => { gl.deleteBuffer(buffer); gl.deleteBuffer(quad); gl.deleteVertexArray(vao); gl.deleteTexture(texture); gl.deleteFramebuffer(fb); gl.deleteRenderbuffer(depth); });
        if (!buffer || !quad || !texture || !fb || !depth || !vao)
            throw Error('allocation');
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, quad);
        gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), gl.STATIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 8, 0);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);
        gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
        gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, texture, 0);
        gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
        gl.framebufferRenderbuffer(gl.FRAMEBUFFER, gl.DEPTH_ATTACHMENT, gl.RENDERBUFFER, depth);
        const lost = (e) => { e.preventDefault(); releaseWorld(canvas); };
        canvas.addEventListener('webglcontextlost', lost);
        cleanup.push(() => canvas.removeEventListener('webglcontextlost', lost));
        return { gl, main, edges, finish, buffer, quad, vao, texture, fb, depth, dispose, w: 0, h: 0 };
    }
    catch {
        dispose();
        return;
    }
}
const layers = new WeakMap();
export function releaseWorld(canvas) { layers.get(canvas)?.dispose(); layers.delete(canvas); }
export function paintWorld(canvas, scene, options, angle, environment, anchors) {
    const env = parseEnvironment(environment);
    const { width, height } = canvas.getBoundingClientRect();
    const ratio = Math.min(globalThis.devicePixelRatio || 1, 2), w = Math.round(width * ratio), h = Math.round(height * ratio);
    if (!w || !h || w * h > 16_777_216 || scene.marks.length + scene.links.length * 2 > 500_000)
        return null;
    try {
        const layer = layers.get(canvas) ?? initialize(canvas);
        if (!layer)
            return null;
        layers.set(canvas, layer);
        const { gl, main, edges, finish, texture, fb, buffer, depth, vao } = layer;
        if (gl.isContextLost())
            return null;
        gl.bindFramebuffer(gl.FRAMEBUFFER, fb);
        if (layer.w !== w || layer.h !== h) {
            canvas.width = w;
            canvas.height = h;
            gl.bindTexture(gl.TEXTURE_2D, texture);
            gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, w, h, 0, gl.RGBA, gl.UNSIGNED_BYTE, null);
            gl.bindRenderbuffer(gl.RENDERBUFFER, depth);
            gl.renderbufferStorage(gl.RENDERBUFFER, gl.DEPTH_COMPONENT24, w, h);
            if (gl.checkFramebufferStatus(gl.FRAMEBUFFER) !== gl.FRAMEBUFFER_COMPLETE)
                throw Error('framebuffer');
            layer.w = w;
            layer.h = h;
        }
        const marks = project(scene, width, height, options.camera, angle, anchors);
        const byId = new Map(marks.map(m => [m.node.id, m]));
        const data = new Float32Array((marks.length + scene.links.length * 2) * 9);
        let i = 0;
        function emit(m, tint) {
            if (!/^#[\da-f]{6}$/i.test(tint))
                throw Error('color');
            const rgb = parseInt(tint.slice(1), 16);
            data[i++] = 2 * m.x / width - 1;
            data[i++] = 1 - 2 * m.y / height;
            data[i++] = m.depth / 3 - 1;
            data[i++] = (rgb >> 16) / 255;
            data[i++] = ((rgb >> 8) & 255) / 255;
            data[i++] = (rgb & 255) / 255;
            data[i++] = m.r * ratio;
            data[i++] = m.depth / 6;
            data[i++] = m.node.id === options.selected ? 1 : Math.min(1, (m.node.metrics?.running ?? 0) * .16 + (m.node.metrics?.queued ?? 0) * .06);
        }
        for (const m of marks)
            emit(m, m.node.id === options.selected || options.highlight?.has(m.node.id) ? '#ffffff' : options.color(m.node));
        if (options.style !== 'tiles')
            for (const { edge } of scene.links) {
                const a = byId.get(edge.source), b = byId.get(edge.target);
                const tint = options.linkColor?.(edge.kind, b.node) ?? options.color(b.node);
                emit(a, tint);
                emit(b, tint);
            }
        const rgb = parseInt(env.background.slice(1), 16);
        gl.viewport(0, 0, w, h);
        gl.clearColor((rgb >> 16) / 255, ((rgb >> 8) & 255) / 255, (rgb & 255) / 255, 1);
        gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
        gl.enable(gl.DEPTH_TEST);
        gl.useProgram(main);
        gl.bindVertexArray(vao);
        gl.bindBuffer(gl.ARRAY_BUFFER, buffer);
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
        for (const [j, size, offset] of [[1, 3, 0], [2, 3, 12], [3, 1, 24], [4, 1, 28], [5, 1, 32]]) {
            gl.enableVertexAttribArray(j);
            gl.vertexAttribPointer(j, size, gl.FLOAT, false, 36, offset);
            gl.vertexAttribDivisor(j, 1);
        }
        gl.uniform2f(gl.getUniformLocation(main, 'viewport'), w, h);
        gl.uniform1f(gl.getUniformLocation(main, 'focal'), Math.min(w, h) * 1.32 * options.camera.zoom);
        gl.uniform1f(gl.getUniformLocation(main, 'lightLevel'), env.light);
        gl.uniform1f(gl.getUniformLocation(main, 'haze'), env.haze);
        gl.uniform3f(gl.getUniformLocation(main, 'background'), (rgb >> 16) / 255, ((rgb >> 8) & 255) / 255, (rgb & 255) / 255);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, marks.length);
        gl.bindVertexArray(null);
        if (i > marks.length * 9) {
            gl.useProgram(edges);
            gl.enableVertexAttribArray(0);
            gl.vertexAttribPointer(0, 3, gl.FLOAT, false, 36, 0);
            gl.enableVertexAttribArray(1);
            gl.vertexAttribPointer(1, 3, gl.FLOAT, false, 36, 12);
            gl.drawArrays(gl.LINES, marks.length, i / 9 - marks.length);
            gl.disableVertexAttribArray(0);
            gl.disableVertexAttribArray(1);
        }
        gl.bindFramebuffer(gl.FRAMEBUFFER, null);
        gl.disable(gl.DEPTH_TEST);
        gl.useProgram(finish);
        gl.bindTexture(gl.TEXTURE_2D, texture);
        gl.drawArrays(gl.TRIANGLES, 0, 3);
        if (gl.getError() !== gl.NO_ERROR)
            throw Error('render');
        return marks.filter(m => m.x >= -m.r && m.y >= -m.r && m.x <= width + m.r && m.y <= height + m.r);
    }
    catch {
        releaseWorld(canvas);
        return null;
    }
}
