import { admit } from './aperture.js';
/** Report only positively observed changes within one fresh, monotonic aperture stream. */
export function transitions(before, after) {
    const next = admit(after);
    if (!before)
        return [];
    const prev = admit(before);
    if (prev.aperture.stale || next.aperture.stale ||
        prev.source !== next.source || prev.aperture.id !== next.aperture.id ||
        prev.aperture.scope !== next.aperture.scope || prev.aperture.generation !== next.aperture.generation ||
        next.revision <= prev.revision)
        return [];
    const oldNodes = new Map();
    for (const node of prev.graph.nodes)
        oldNodes.set(node.id, node);
    const result = [];
    for (const node of next.graph.nodes) {
        const old = oldNodes.get(node.id);
        if (!old) {
            result.push({ id: node.id, kind: 'appeared' });
        }
        else if (old.state !== node.state) {
            result.push({ id: node.id, kind: 'state', from: old.state, to: node.state });
        }
        else if ((node.seq ?? 0) > (old.seq ?? 0)) {
            result.push({ id: node.id, kind: 'activity' });
        }
    }
    const reported = new Set(result.map(event => event.id));
    const edgeKey = (edge) => JSON.stringify([edge.source, edge.target, edge.kind]);
    const oldEdges = new Set();
    for (const edge of prev.graph.edges)
        oldEdges.add(edgeKey(edge));
    for (const edge of next.graph.edges) {
        if (!oldEdges.has(edgeKey(edge))) {
            for (const id of [edge.source, edge.target]) {
                if (!reported.has(id)) {
                    result.push({ id, kind: 'linked' });
                    reported.add(id);
                }
            }
        }
    }
    return result;
}
