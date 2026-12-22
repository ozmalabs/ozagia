import { admit } from './aperture.js';
const edgeKey = (edge) => JSON.stringify([edge.source, edge.target, edge.kind]);
const countEdges = (edges) => {
    const counts = new Map();
    for (const edge of edges)
        counts.set(edgeKey(edge), (counts.get(edgeKey(edge)) ?? 0) + 1);
    return counts;
};
/** Applies only contiguous deltas to an admitted snapshot; refusal drops the unsafe base. */
export class GraphStream {
    snapshot;
    current() { return this.snapshot && admit(this.snapshot); }
    clear() { this.snapshot = undefined; }
    accept(snapshot) {
        this.clear();
        const next = admit(snapshot);
        if (next.aperture.stale)
            throw new Error('Stale stream snapshot');
        this.snapshot = next;
        return admit(next);
    }
    patch(delta) {
        const base = this.snapshot;
        try {
            if (!base || base.aperture.stale || delta.source !== base.source ||
                delta.apertureId !== base.aperture.id || delta.scope !== base.aperture.scope ||
                delta.generation !== base.aperture.generation || delta.baseRevision !== base.revision ||
                !Number.isSafeInteger(delta.revision) || delta.revision <= delta.baseRevision ||
                !Array.isArray(delta.upsertNodes) || !Array.isArray(delta.removeNodeIds) ||
                !Array.isArray(delta.addEdges) || !Array.isArray(delta.removeEdges))
                throw new Error('Refused graph delta');
            const removed = new Set(delta.removeNodeIds);
            const nodes = new Map(base.graph.nodes.filter(n => !removed.has(n.id)).map(n => [n.id, n]));
            if (removed.size !== delta.removeNodeIds.length || nodes.size + removed.size !== base.graph.nodes.length ||
                delta.upsertNodes.some(n => removed.has(n.id)) || new Set(delta.upsertNodes.map(n => n.id)).size !== delta.upsertNodes.length) {
                throw new Error('Conflicting or absent node identity');
            }
            for (const node of delta.upsertNodes)
                nodes.set(node.id, node);
            // Edge removals consume one matching occurrence each, preserving multiplicity.
            const counts = countEdges(delta.removeEdges);
            const remaining = base.graph.edges.filter(edge => {
                const key = edgeKey(edge), count = counts.get(key);
                if (!count)
                    return nodes.has(edge.source) && nodes.has(edge.target);
                if (count === 1)
                    counts.delete(key);
                else
                    counts.set(key, count - 1);
                return false;
            });
            if (counts.size)
                throw new Error('Removing absent graph edge');
            const next = admit({
                source: base.source, revision: delta.revision,
                aperture: { ...base.aperture }, graph: { nodes: [...nodes.values()], edges: remaining.concat(delta.addEdges) },
            });
            this.snapshot = next;
            return admit(next);
        }
        catch (error) {
            this.clear();
            throw error;
        }
    }
}
