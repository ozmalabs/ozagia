import { transitions } from './transitions.js';
/** Pick the most important positively observed event in a fresh stream. */
export function significantEvent(before, after, scene) {
    const marks = new Map(scene.marks.map(mark => [mark.node.id, mark]));
    const rank = { failure: 0, blocked: 1, state: 2, activity: 3, appeared: 4, linked: 5 };
    const candidates = transitions(before, after).filter(event => marks.has(event.id)).map(event => {
        const state = marks.get(event.id).node.state?.toLowerCase() ?? '';
        const failure = /^(failed|failure|error|fault|faulted)$/.test(state);
        const blocked = /^(blocked|waiting|stuck)$/.test(state);
        return { id: event.id, rank: failure ? 0 : blocked ? 1 : rank[event.kind] ?? 9 };
    }).sort((a, b) => a.rank - b.rank || a.id.localeCompare(b.id));
    return candidates[0]?.id;
}
export class QualityController {
    quality = 'full';
    high = 0;
    low = 0;
    sample(ms) {
        if (!Number.isFinite(ms) || ms < 0)
            throw new RangeError('Frame cost must be finite and non-negative');
        if (ms > 24) {
            this.high++;
            this.low = 0;
        }
        else if (ms < 13) {
            this.low++;
            this.high = 0;
        }
        else {
            this.high = 0;
            this.low = 0;
        }
        if (this.high >= 3) {
            this.quality = this.quality === 'full' ? 'balanced' : 'economy';
            this.high = 0;
        }
        if (this.low >= 8) {
            this.quality = this.quality === 'economy' ? 'balanced' : 'full';
            this.low = 0;
        }
        return this.quality;
    }
    reset() { this.quality = 'full'; this.high = 0; this.low = 0; }
}
export function probeGpu(canvas) {
    try {
        const gl = canvas.getContext('webgl2');
        if (!gl || gl.isContextLost())
            return { available: false, maxTextureSize: 0, maxPointSize: 0 };
        const texture = gl.getParameter(gl.MAX_TEXTURE_SIZE);
        const points = gl.getParameter(gl.ALIASED_POINT_SIZE_RANGE);
        if (!Number.isFinite(texture) || texture <= 0 || !points || !Number.isFinite(points[1]))
            return { available: false, maxTextureSize: 0, maxPointSize: 0 };
        return { available: true, maxTextureSize: texture, maxPointSize: points[1] };
    }
    catch {
        return { available: false, maxTextureSize: 0, maxPointSize: 0 };
    }
}
