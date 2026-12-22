import { admit } from './aperture.js';
/** Return visible links newly observed or activated by a visible endpoint. */
export function observedFlows(before, after, scene) {
    const next = admit(after);
    const visible = new Set(scene.marks.map(mark => mark.node.id));
    const prev = before ? admit(before) : undefined;
    const same = !!prev && !prev.aperture.stale && !next.aperture.stale && prev.source === next.source &&
        prev.aperture.id === next.aperture.id && prev.aperture.scope === next.aperture.scope &&
        prev.aperture.generation === next.aperture.generation && next.revision > prev.revision;
    if (!same)
        return new Set();
    const oldSeq = new Map(prev.graph.nodes.map(n => [n.id, n.seq]));
    const active = new Set(next.graph.nodes.filter(n => {
        const prior = oldSeq.get(n.id);
        return prior !== undefined && n.seq !== undefined && n.seq > prior;
    }).map(n => n.id));
    const old = new Set(prev.graph.edges.map(edge => JSON.stringify([edge.source, edge.target, edge.kind])));
    const current = new Set(next.graph.edges.map(edge => JSON.stringify([edge.source, edge.target, edge.kind])));
    const result = new Set();
    for (const link of scene.links) {
        const { source, target, kind } = link.edge;
        const key = JSON.stringify([source, target, kind]);
        if (current.has(key) && visible.has(source) && visible.has(target) && (!old.has(key) || active.has(source) || active.has(target)))
            result.add(key);
    }
    return result;
}
const keys = ['zoom', 'panX', 'panY', 'yaw', 'pitch', 'seconds'];
function validRecord(value) {
    return value !== null && typeof value === 'object' && !Array.isArray(value);
}
export function parseShots(value) {
    if (!Array.isArray(value) || value.length > 24)
        throw new Error('Invalid choreography shots');
    return value.map(item => {
        if (!validRecord(item) || Object.keys(item).length !== keys.length || keys.some(key => !Object.hasOwn(item, key)))
            throw new Error('Invalid choreography shot fields');
        const s = item;
        if (!keys.every(key => typeof s[key] === 'number' && Number.isFinite(s[key])) || s.zoom < 1 || s.zoom > 100 ||
            Math.abs(s.panX) > 100 || Math.abs(s.panY) > 100 || Math.abs(s.yaw) > 2 * Math.PI || Math.abs(s.pitch) > 1.56 || s.seconds < 0.5 || s.seconds > 30) {
            throw new Error('Invalid choreography shot');
        }
        return { ...s };
    });
}
export function shotAt(shots, seconds) {
    if (!shots.length)
        return undefined;
    if (seconds <= 0)
        return { ...shots[0] };
    let elapsed = 0;
    for (let i = 0; i < shots.length - 1; i++) {
        const duration = shots[i].seconds;
        if (seconds <= elapsed + duration) {
            const raw = (seconds - elapsed) / duration, t = raw * raw * (3 - 2 * raw);
            const a = shots[i], b = shots[i + 1];
            return { zoom: a.zoom + (b.zoom - a.zoom) * t, panX: a.panX + (b.panX - a.panX) * t, panY: a.panY + (b.panY - a.panY) * t,
                yaw: a.yaw + (b.yaw - a.yaw) * t, pitch: a.pitch + (b.pitch - a.pitch) * t, seconds: a.seconds + (b.seconds - a.seconds) * t };
        }
        elapsed += duration;
    }
    return { ...shots[shots.length - 1] };
}
