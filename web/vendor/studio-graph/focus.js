import { validate } from './model.js';
/** Keep a bounded, bidirectional breadth-first neighborhood around one node. */
export function focus(graph, center, depth, limit) {
    if (!Number.isSafeInteger(depth) || depth < 0)
        throw new RangeError('depth must be a non-negative safe integer');
    if (!Number.isSafeInteger(limit) || limit < 1)
        throw new RangeError('limit must be a positive safe integer');
    validate(graph);
    const byId = new Map(graph.nodes.map((node, index) => [node.id, index]));
    const centerIndex = byId.get(center);
    if (centerIndex === undefined)
        throw new Error('Focus center is absent from graph');
    // Build incident lists in input order, so traversal is stable without sorting IDs.
    const incident = Array.from({ length: graph.nodes.length }, () => []);
    for (let i = 0; i < graph.edges.length; i++) {
        const edge = graph.edges[i];
        incident[byId.get(edge.source)].push(i);
        if (edge.target !== edge.source)
            incident[byId.get(edge.target)].push(i);
    }
    const kept = new Uint8Array(graph.nodes.length);
    const distance = new Int32Array(graph.nodes.length);
    const queue = new Int32Array(Math.min(limit, graph.nodes.length));
    let head = 0, tail = 0;
    kept[centerIndex] = 1;
    queue[tail++] = centerIndex;
    while (head < tail) {
        const current = queue[head++];
        if (distance[current] >= depth)
            continue;
        for (const edgeIndex of incident[current]) {
            const edge = graph.edges[edgeIndex];
            const other = byId.get(edge.source) === current ? byId.get(edge.target) : byId.get(edge.source);
            if (kept[other])
                continue;
            if (tail >= limit)
                continue;
            kept[other] = 1;
            distance[other] = distance[current] + 1;
            queue[tail++] = other;
        }
    }
    const nodes = graph.nodes.filter((_, i) => kept[i]);
    const edges = graph.edges.filter(edge => kept[byId.get(edge.source)] && kept[byId.get(edge.target)]);
    const result = { nodes, edges };
    const omittedNodes = graph.nodes.length - nodes.length;
    const omittedEdges = graph.edges.length - edges.length;
    return { graph: result, omittedNodes, omittedEdges, truncated: omittedNodes > 0 || omittedEdges > 0 };
}
