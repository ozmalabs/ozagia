/** Reject the entire document on a malformed or unsupported condition. */
export function parseBehaviors(value) {
    if (!Array.isArray(value) || value.length > 16)
        throw Error('Invalid condition list');
    const result = [];
    for (const item of value) {
        if (!item || typeof item !== 'object' || Array.isArray(item) || Object.keys(item).length !== 4)
            throw Error('Invalid condition');
        const rule = item;
        if ((rule.metric !== 'running' && rule.metric !== 'queued' && rule.metric !== 'attempts') ||
            typeof rule.threshold !== 'number' || !Number.isInteger(rule.threshold) || rule.threshold < 1 || rule.threshold > 1_000_000 ||
            typeof rule.color !== 'string' || !/^#[0-9a-fA-F]{6}$/.test(rule.color) ||
            typeof rule.scale !== 'number' || !Number.isFinite(rule.scale) || rule.scale < 0.5 || rule.scale > 2)
            throw Error('Invalid condition');
        result.push({ metric: rule.metric, threshold: rule.threshold, color: rule.color, scale: rule.scale });
    }
    return result;
}
/** Apply the first matching rule per node without mutating the source scene. */
export function applyBehaviors(scene, rules) {
    const colors = new Map();
    const marks = scene.marks.map(mark => {
        const metrics = mark.node.metrics;
        if (!metrics)
            return mark;
        const rule = rules.find(candidate => metrics[candidate.metric] >= candidate.threshold);
        if (!rule)
            return mark;
        colors.set(mark.node.id, rule.color);
        return { ...mark, r: mark.r * rule.scale };
    });
    const ids = new Map(marks.map(m => [m.node.id, m]));
    return { scene: { ...scene, marks, links: scene.links.map(l => ({ ...l, from: ids.get(l.edge.source), to: ids.get(l.edge.target) })) }, colors };
}
