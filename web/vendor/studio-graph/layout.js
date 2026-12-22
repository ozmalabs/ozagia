const DEFAULT_GROUP = '';
const groupOf = (node, options) => options.groupBy?.(node) ?? node.group ?? DEFAULT_GROUP;
const dimensions = (options) => ({ width: Math.max(1, options.width), height: Math.max(1, options.height) });
function scene(graph, marks, width, height) {
    const byId = new Map(marks.map((mark) => [mark.node.id, mark]));
    const links = [];
    for (const edge of graph.edges) {
        const from = byId.get(edge.source);
        const to = byId.get(edge.target);
        if (from && to)
            links.push({ from, to, edge });
    }
    return { marks, links, width, height };
}
function grouped(nodes, options) {
    const groups = new Map();
    for (const node of nodes) {
        const key = groupOf(node, options);
        let values = groups.get(key);
        if (!values)
            groups.set(key, (values = []));
        values.push(node);
    }
    return groups;
}
/** Radial cluster layout. Group centers occupy a ring; members fill deterministic concentric arcs. */
export const orbit = (graph, options) => {
    const { width, height } = dimensions(options);
    const groups = [...grouped(graph.nodes, options).entries()];
    const marks = [];
    const cx = width / 2;
    const cy = height / 2;
    const base = Math.min(width, height);
    const clusterRing = groups.length <= 1 ? 0 : base * 0.29;
    groups.forEach(([, nodes], gi) => {
        const centerAngle = -Math.PI / 2 + (Math.PI * 2 * gi) / Math.max(groups.length, 1);
        const gx = cx + Math.cos(centerAngle) * clusterRing;
        const gy = cy + Math.sin(centerAngle) * clusterRing;
        const n = nodes.length;
        if (n === 1) {
            marks.push({ node: nodes[0], x: gx, y: gy, r: Math.max(3, Math.min(9, base * 0.018)) });
            return;
        }
        // Arc radii expand with cluster size, while ring phase is fixed for stable positions.
        const rings = Math.ceil(Math.sqrt(n / 4));
        const outer = groups.length === 1 ? base * .4 : Math.min(base * .17, clusterRing * Math.sin(Math.PI / groups.length) * .92);
        const step = outer / rings;
        for (let i = 0; i < n; i++) {
            const ring = Math.floor(Math.sqrt(i / 4));
            const start = 4 * ring * ring;
            const inRing = Math.min(8 * ring + 4, n - start);
            const radius = step * (ring + 1);
            const angle = -Math.PI / 2 + (Math.PI * 2 * (i - start)) / inRing + ring * 0.37;
            marks.push({ node: nodes[i], x: gx + Math.cos(angle) * radius, y: gy + Math.sin(angle) * radius, r: Math.max(1, Math.min(8, step * .24)) });
        }
    });
    return scene(graph, marks, width, height);
};
/** Left-to-right longest-path ranks; strongly connected regions are safely condensed as one rank. */
export const layers = (graph, options) => {
    const { width, height } = dimensions(options);
    const nodes = graph.nodes;
    const index = new Map(nodes.map((node, i) => [node.id, i]));
    const adj = nodes.map(() => []);
    for (const edge of graph.edges) {
        const a = index.get(edge.source), b = index.get(edge.target);
        if (a !== undefined && b !== undefined)
            adj[a].push(b);
    }
    // Iterative Kosaraju avoids recursion limits on long 1000+ node chains.
    const rev = nodes.map(() => []);
    adj.forEach((tos, a) => tos.forEach((b) => rev[b].push(a)));
    const seen = new Uint8Array(nodes.length), order = [];
    for (let root = 0; root < nodes.length; root++)
        if (!seen[root]) {
            const stack = [[root, 0]];
            seen[root] = 1;
            while (stack.length) {
                const top = stack[stack.length - 1];
                if (top[1] < adj[top[0]].length) {
                    const next = adj[top[0]][top[1]++];
                    if (!seen[next]) {
                        seen[next] = 1;
                        stack.push([next, 0]);
                    }
                }
                else {
                    order.push(top[0]);
                    stack.pop();
                }
            }
        }
    const comp = new Int32Array(nodes.length).fill(-1), members = [];
    for (let oi = order.length - 1; oi >= 0; oi--) {
        const root = order[oi];
        if (comp[root] !== -1)
            continue;
        const c = members.length, group = [], stack = [root];
        comp[root] = c;
        while (stack.length) {
            const v = stack.pop();
            group.push(v);
            for (const p of rev[v])
                if (comp[p] === -1) {
                    comp[p] = c;
                    stack.push(p);
                }
        }
        members.push(group);
    }
    const dag = members.map(() => new Set());
    const indegree = new Int32Array(members.length);
    adj.forEach((tos, a) => tos.forEach((b) => { const x = comp[a], y = comp[b]; if (x !== y && !dag[x].has(y)) {
        dag[x].add(y);
        indegree[y]++;
    } }));
    const rank = new Int32Array(members.length), queue = [];
    for (let c = 0; c < members.length; c++)
        if (!indegree[c])
            queue.push(c);
    for (let q = 0; q < queue.length; q++) {
        const c = queue[q];
        for (const next of dag[c]) {
            rank[next] = Math.max(rank[next], rank[c] + 1);
            if (--indegree[next] === 0)
                queue.push(next);
        }
    }
    const columns = [];
    for (let i = 0; i < nodes.length; i++)
        (columns[rank[comp[i]]] ??= []).push(i);
    const maxRank = Math.max(0, columns.length - 1), maxCount = columns.reduce((n, c) => Math.max(n, c.length), 1);
    const logicalWidth = Math.max(width, (maxRank + 1) * 180), logicalHeight = Math.max(height, maxCount * 64);
    const marks = new Array(nodes.length);
    columns.forEach((column, col) => column?.forEach((idx, row) => { marks[idx] = { node: nodes[idx], x: maxRank ? 85 + col * ((logicalWidth - 170) / maxRank) : logicalWidth / 2, y: (row + .5) * logicalHeight / column.length, r: 8 }; }));
    return scene(graph, marks, logicalWidth, logicalHeight);
};
/** Dense row-major group tiles that use the complete requested area. */
export const matrix = (graph, options) => {
    const { width, height } = dimensions(options);
    const groups = [...grouped(graph.nodes, options).values()];
    const marks = [];
    const total = graph.nodes.length;
    const cols = Math.max(1, Math.ceil(Math.sqrt(total * width / height)));
    const cellW = width / cols;
    let offset = 0;
    for (const nodes of groups) {
        for (let i = 0; i < nodes.length; i++) {
            const global = offset + i;
            const x = (global % cols + 0.5) * cellW;
            const y = (Math.floor(global / cols) + 0.5) * (height / Math.max(1, Math.ceil(total / cols)));
            const spacing = Math.min(cellW, height / Math.max(1, Math.ceil(total / cols)));
            marks.push({ node: nodes[i], x, y, r: Math.max(1, spacing * 0.48) });
        }
        offset += nodes.length;
    }
    return scene(graph, marks, width, height);
};
