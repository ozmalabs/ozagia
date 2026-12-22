const PER_NODE = 6;
const TOTAL = 4096;
/** Build a stable set of orbit parameters only for marks with measured running work. */
export function particleGeometry(marks) {
    const particles = [];
    for (const mark of marks) {
        const running = mark.node.metrics?.running;
        if (!Number.isSafeInteger(running) || running <= 0 || !Number.isFinite(mark.x) || !Number.isFinite(mark.y) || !Number.isFinite(mark.r))
            continue;
        const count = Math.min(PER_NODE, running, TOTAL - particles.length);
        for (let i = 0; i < count; i++) {
            // Stable identity-derived phase: no random state and no synthetic activity.
            const id = mark.node.id;
            let hash = 2166136261;
            for (let j = 0; j < id.length; j++)
                hash = Math.imul(hash ^ id.charCodeAt(j), 16777619);
            const seed = (hash >>> 0) / 4294967296;
            particles.push({ x: mark.x, y: mark.y, radius: Math.max(0, mark.r), phase: (seed + i * 0.61803398875) * Math.PI * 2, speed: 0.7 + ((seed * 997 + i * 37) % 1) * 0.6, orbit: Math.max(2, mark.r * 1.55) + i * 1.25 });
        }
        if (particles.length >= TOTAL)
            break;
    }
    return particles;
}
const layers = new WeakMap();
/** Paint worker activity onto an independent, transparent WebGL2 canvas. */
export function paintParticles(canvas, marks, timeSeconds) {
    try {
        if (!Number.isFinite(timeSeconds))
            return 0;
        const box = canvas.getBoundingClientRect();
        if (!box.width || !box.height)
            return 0;
        const particles = particleGeometry(marks);
        if (!particles.length) {
            const layer = layers.get(canvas);
            if (layer && !layer.gl.isContextLost())
                layer.gl.clear(layer.gl.COLOR_BUFFER_BIT);
            return 0;
        }
        let layer = layers.get(canvas);
        if (!layer) {
            const gl = canvas.getContext('webgl2', { alpha: true, antialias: false });
            if (!gl || gl.isContextLost())
                return 0;
            const program = gl.createProgram(), buffer = gl.createBuffer();
            if (!program || !buffer)
                return 0;
            const compile = (type, source) => {
                const shader = gl.createShader(type);
                if (!shader)
                    return false;
                gl.shaderSource(shader, source);
                gl.compileShader(shader);
                if (!gl.getShaderParameter(shader, gl.COMPILE_STATUS)) {
                    gl.deleteShader(shader);
                    return false;
                }
                gl.attachShader(program, shader);
                gl.deleteShader(shader);
                return true;
            };
            if (!compile(gl.VERTEX_SHADER, `#version 300 es
        layout(location=0) in vec2 origin; layout(location=1) in vec4 data;
        uniform vec2 viewport; uniform float clock;
        void main(){float a=data.x+clock*data.y; vec2 p=origin+vec2(cos(a),sin(a))*data.z;
          gl_Position=vec4(p.x/viewport.x*2.-1.,1.-p.y/viewport.y*2.,0.,1.);gl_PointSize=3.;}`) ||
                !compile(gl.FRAGMENT_SHADER, `#version 300 es
        precision mediump float; out vec4 pixel;
        void main(){float d=length(gl_PointCoord*2.-1.);float a=(1.-smoothstep(.35,1.,d))*.8;pixel=vec4(.45*a,.9*a,1.*a,a);}`)) {
                gl.deleteBuffer(buffer);
                gl.deleteProgram(program);
                return 0;
            }
            gl.linkProgram(program);
            if (!gl.getProgramParameter(program, gl.LINK_STATUS)) {
                gl.deleteBuffer(buffer);
                gl.deleteProgram(program);
                return 0;
            }
            const lost = (event) => { event.preventDefault(); releaseParticles(canvas); };
            canvas.addEventListener('webglcontextlost', lost);
            layer = { gl, program, buffer, lost };
            layers.set(canvas, layer);
        }
        const { gl } = layer;
        if (gl.isContextLost())
            return 0;
        const ratio = Math.min(globalThis.devicePixelRatio || 1, 2);
        const width = Math.round(box.width * ratio), height = Math.round(box.height * ratio);
        if (canvas.width !== width)
            canvas.width = width;
        if (canvas.height !== height)
            canvas.height = height;
        const data = new Float32Array(particles.length * 6);
        for (let i = 0; i < particles.length; i++) {
            const p = particles[i], k = i * 6;
            data[k] = p.x * ratio;
            data[k + 1] = p.y * ratio;
            data[k + 2] = p.phase;
            data[k + 3] = p.speed;
            data[k + 4] = p.orbit * ratio;
            data[k + 5] = 0;
        }
        gl.viewport(0, 0, width, height);
        gl.clearColor(0, 0, 0, 0);
        gl.clear(gl.COLOR_BUFFER_BIT);
        gl.useProgram(layer.program);
        gl.bindBuffer(gl.ARRAY_BUFFER, layer.buffer);
        gl.bufferData(gl.ARRAY_BUFFER, data, gl.DYNAMIC_DRAW);
        gl.enableVertexAttribArray(0);
        gl.vertexAttribPointer(0, 2, gl.FLOAT, false, 24, 0);
        gl.enableVertexAttribArray(1);
        gl.vertexAttribPointer(1, 4, gl.FLOAT, false, 24, 8);
        gl.uniform2f(gl.getUniformLocation(layer.program, 'viewport'), width, height);
        gl.uniform1f(gl.getUniformLocation(layer.program, 'clock'), timeSeconds);
        gl.enable(gl.BLEND);
        gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
        gl.drawArrays(gl.POINTS, 0, particles.length);
        return gl.getError() === gl.NO_ERROR ? particles.length : 0;
    }
    catch {
        return 0;
    }
}
export function releaseParticles(canvas) {
    const layer = layers.get(canvas);
    if (!layer)
        return;
    canvas.removeEventListener('webglcontextlost', layer.lost);
    layer.gl.deleteBuffer(layer.buffer);
    layer.gl.deleteProgram(layer.program);
    layers.delete(canvas);
}
