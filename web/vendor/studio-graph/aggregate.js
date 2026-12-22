import { validate } from './model.js';
/** Collapse nodes into deterministic clusters while retaining membership and edge multiplicity. */
export function aggregate(graph, by) {
    validate(graph);
    if (!['group', 'kind', 'state', 'group-kind', 'group-state'].includes(by))
        throw new Error('Unsupported aggregation');
    const buckets = new Map();
    const part = (value) => value === undefined ? 'undefined' : value;
    const keyOf = (n) => {
        switch (by) {
            case 'group': return JSON.stringify([n.group]);
            case 'kind': return JSON.stringify([n.kind]);
            case 'state': return JSON.stringify([n.state]);
            case 'group-kind': return JSON.stringify([n.group, n.kind]);
            case 'group-state': return JSON.stringify([n.group, n.state]);
        }
    };
    for (const node of graph.nodes) {
        const key = keyOf(node);
        const bucket = buckets.get(key);
        if (bucket)
            bucket.push(node);
        else
            buckets.set(key, [node]);
    }
    const nodeCluster = new Map();
    const sourceIds = new Set(graph.nodes.map(n => n.id));
    const members = new Map();
    const states = new Map();
    const nodes = [...buckets].map(([key, bucket]) => {
        // Selection must never jump to another group when an earlier bucket disappears.
        let id = `cluster:${by}:${key}`;
        while (sourceIds.has(id))
            id = `\u0000${id}`;
        for (const n of bucket)
            nodeCluster.set(n.id, id);
        members.set(id, bucket.map(n => n.id));
        const counts = Object.create(null);
        for (const n of bucket) {
            const state = part(n.state);
            counts[state] = (counts[state] ?? 0) + 1;
        }
        states.set(id, counts);
        const distinct = Object.keys(counts);
        const parts = JSON.parse(key);
        const label = parts.map(p => p ?? '(unspecified)').join(' / ');
        return { id, label, group: by.startsWith('group') ? bucket[0].group : undefined,
            kind: 'cluster', state: distinct.length === 1 ? distinct[0] : 'mixed' };
    });
    const pairWeights = new Map();
    const internal = new Map();
    for (const edge of graph.edges) {
        const source = nodeCluster.get(edge.source);
        const target = nodeCluster.get(edge.target);
        if (source === target) {
            internal.set(source, (internal.get(source) ?? 0) + 1);
            continue;
        }
        const key = JSON.stringify([source, target, edge.kind]);
        const existing = pairWeights.get(key);
        if (existing)
            existing.count++;
        else
            pairWeights.set(key, { edge: { source, target, kind: edge.kind }, count: 1 });
    }
    const weights = new Map();
    const edges = [...pairWeights.values()].map(({ edge, count }) => { weights.set(edge, count); return edge; });
    return { graph: { nodes, edges }, members, states, weights, internal };
}
