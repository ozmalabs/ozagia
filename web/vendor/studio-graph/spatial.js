import { validate } from './model.js';
/** Place graph nodes on a deterministic group-organized sphere and project them into the viewport. */
export function spatial(graph, options, camera = {}) {
    validate(graph);
    if (!Number.isFinite(options.width) || !Number.isFinite(options.height) || options.width < 0 || options.height < 0) {
        throw new Error('Invalid spatial viewport');
    }
    const finite = (value, fallback) => {
        if (value === undefined)
            return fallback;
        if (!Number.isFinite(value))
            throw new Error('Invalid spatial camera');
        return value;
    };
    const yaw = finite(camera.yaw, 0);
    const pitch = Math.max(-Math.PI / 2 + 0.01, Math.min(Math.PI / 2 - 0.01, finite(camera.pitch, 0)));
    const distance = Math.max(1.25, Math.min(10, finite(camera.distance, 3)));
    const groupBy = options.groupBy ?? (node => node.group ?? '');
    const groups = new Map();
    for (const node of graph.nodes) {
        const group = groupBy(node);
        if (typeof group !== 'string')
            throw new Error('Invalid spatial group');
        const items = groups.get(group);
        if (items)
            items.push(node);
        else
            groups.set(group, [node]);
    }
    const orderedGroups = [...groups.keys()].sort();
    const positions = new Map();
    const golden = Math.PI * (3 - Math.sqrt(5));
    for (let gi = 0; gi < orderedGroups.length; gi++) {
        const items = groups.get(orderedGroups[gi]);
        items.sort((a, b) => a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
        const count = items.length;
        for (let i = 0; i < count; i++) {
            // Each group receives an angular sector; nodes are evenly spread vertically within it.
            const v = (i + 0.5) / count;
            const z = 1 - 2 * v;
            const ring = Math.sqrt(Math.max(0, 1 - z * z));
            const sector = 2 * Math.PI / orderedGroups.length;
            const angle = sector * (gi + ((i * golden + Math.PI / 4) % (2 * Math.PI)) / (2 * Math.PI));
            positions.set(items[i].id, { x: ring * Math.cos(angle), y: ring * Math.sin(angle), z });
        }
    }
    const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
    const cx = options.width / 2, centerY = options.height / 2;
    const scale = Math.min(options.width, options.height) * 0.42;
    const depths = new Map();
    const marks = graph.nodes.map(node => {
        const p = positions.get(node.id);
        const x1 = p.x * cy + p.z * sy;
        const y1 = p.y;
        const z1 = p.z * cy - p.x * sy;
        const y2 = y1 * cp - z1 * sp;
        const z2 = y1 * sp + z1 * cp;
        const depth = distance - z2;
        depths.set(node.id, depth);
        const perspective = distance / depth;
        return { node, x: cx + x1 * scale * perspective, y: centerY + y2 * scale * perspective,
            r: Math.max(2, Math.min(12, 5 * perspective)) };
    });
    const byId = new Map(marks.map(mark => [mark.node.id, mark]));
    marks.sort((a, b) => depths.get(b.node.id) - depths.get(a.node.id) || (a.node.id < b.node.id ? -1 : 1));
    return { marks, links: graph.edges.map(edge => ({ from: byId.get(edge.source), to: byId.get(edge.target), edge })),
        width: options.width, height: options.height };
}
