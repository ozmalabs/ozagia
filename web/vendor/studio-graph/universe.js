import { admit } from './aperture.js';
const MAX_ELEMENTS = 10_000;
/** Combine independent, fresh admitted observations into a namespaced offline view. */
export function composeSources(inputs) {
    if (!Array.isArray(inputs) || inputs.length < 2 || inputs.length > 8) {
        throw new Error('A universe requires between 2 and 8 sources');
    }
    const snapshots = inputs.map(admit);
    const identities = new Set();
    let total = 0;
    for (const snapshot of snapshots) {
        if (snapshot.aperture.stale)
            throw new Error('Universe sources must be fresh');
        const identity = JSON.stringify([snapshot.source, snapshot.aperture.id, snapshot.aperture.scope, snapshot.aperture.generation]);
        if (identity.length > 1024)
            throw Error('Source identity too long for composition');
        if (identities.has(identity))
            throw new Error('Duplicate universe source identity');
        identities.add(identity);
        total += snapshot.graph.nodes.length + snapshot.graph.edges.length;
        if (total > MAX_ELEMENTS)
            throw new Error('Universe element limit exceeded');
    }
    const nodes = snapshots.flatMap(snapshot => {
        const prefix = JSON.stringify([snapshot.source, snapshot.aperture.id, snapshot.aperture.scope, snapshot.aperture.generation]);
        const group = snapshots.filter(s => s.source === snapshot.source).length > 1 ? `${snapshot.source} · ${snapshot.aperture.id}` : snapshot.source;
        return snapshot.graph.nodes.map(node => ({ ...node, id: `${prefix}:${JSON.stringify(node.id)}`, group }));
    });
    const edges = snapshots.flatMap(snapshot => {
        const prefix = JSON.stringify([snapshot.source, snapshot.aperture.id, snapshot.aperture.scope, snapshot.aperture.generation]);
        const id = (value) => `${prefix}:${JSON.stringify(value)}`;
        return snapshot.graph.edges.map(edge => ({ ...edge, source: id(edge.source), target: id(edge.target) }));
    });
    const sum = (key) => {
        let total = 0;
        for (const snapshot of snapshots) {
            const count = snapshot.aperture[key];
            if (count === null)
                return null;
            total += count;
            if (!Number.isSafeInteger(total))
                return null;
        }
        return total;
    };
    return {
        source: 'universe',
        revision: 0,
        aperture: { id: JSON.stringify([...identities].sort()), generation: 0, scope: 'offline composition', omittedNodes: sum('omittedNodes'), omittedEdges: sum('omittedEdges'), stale: false },
        graph: { nodes, edges },
    };
}
