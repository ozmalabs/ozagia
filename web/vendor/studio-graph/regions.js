import { semanticLevel, semanticGraph } from './semantic.js';
import { subset } from './model.js';
/** Apply the experience filter before membership, counts and internal links. */
export function regions(graph, kinds, mode, zoom, previous, entered) {
    const allowed = kinds && new Set(kinds);
    const visible = allowed ? subset(graph, n => allowed.has(n.kind)) : graph;
    const level = mode === 'auto' ? (entered && previous ? previous : semanticLevel(visible.nodes.length, zoom, previous)) : mode === 'regions' ? 'overview' : 'detail';
    const result = semanticGraph(visible, level);
    if (!result)
        return { graph: visible, level, members: undefined, entered: undefined };
    const ids = entered && result.members.get(entered);
    if (ids) {
        const set = new Set(ids);
        return { graph: subset(visible, n => set.has(n.id)), level, members: undefined, entered };
    }
    const byId = new Map(visible.nodes.map(n => [n.id, n]));
    for (const node of result.graph.nodes) {
        const members = result.members.get(node.id);
        node.label += ` · ${members.length}`;
        const totals = { running: 0, queued: 0, attempts: 0 };
        let count = 0;
        for (const id of members) {
            const metric = byId.get(id)?.metrics;
            if (!metric)
                continue;
            count++;
            totals.running += metric.running;
            totals.queued += metric.queued;
            totals.attempts += metric.attempts;
        }
        if (count && Object.values(totals).every(Number.isSafeInteger))
            node.metrics = totals;
    }
    return { graph: result.graph, level, members: result.members, entered: undefined };
}
