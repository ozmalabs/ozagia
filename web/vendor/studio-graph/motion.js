import { admit } from './aperture.js';
/** Keys for edges positively observed for the first time in a fresh forward snapshot. */
export function newLinks(before, after) {
    const next = admit(after);
    const result = new Set();
    if (!before)
        return result;
    const prev = admit(before);
    if (prev.aperture.stale || next.aperture.stale || prev.source !== next.source ||
        prev.aperture.id !== next.aperture.id || prev.aperture.scope !== next.aperture.scope ||
        prev.aperture.generation !== next.aperture.generation || next.revision <= prev.revision)
        return result;
    const key = (edge) => JSON.stringify([edge.source, edge.target, edge.kind]);
    const old = new Set(prev.graph.edges.map(key));
    for (const edge of next.graph.edges) {
        const encoded = key(edge);
        if (!old.has(encoded))
            result.add(encoded);
    }
    return result;
}
/** Interpolate a point along a quadratic or cubic Bezier curve. */
export function pointOnCurve(points, t) {
    const u = Math.max(0, Math.min(1, t));
    const [a, b, c, d] = points;
    if (points.length === 3) {
        return { x: (1 - u) ** 2 * a.x + 2 * (1 - u) * u * b.x + u * u * c.x,
            y: (1 - u) ** 2 * a.y + 2 * (1 - u) * u * b.y + u * u * c.y };
    }
    if (points.length === 4) {
        return { x: (1 - u) ** 3 * a.x + 3 * (1 - u) ** 2 * u * b.x + 3 * (1 - u) * u * u * c.x + u ** 3 * d.x,
            y: (1 - u) ** 3 * a.y + 3 * (1 - u) ** 2 * u * b.y + 3 * (1 - u) * u * u * c.y + u ** 3 * d.y };
    }
    throw new Error('A curve must have three or four points');
}
