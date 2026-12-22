export function parseMaterials(value) {
    if (!Array.isArray(value) || value.length > 32)
        throw new Error('Invalid materials');
    return value.map((entry) => {
        if (!entry || typeof entry !== 'object' || Array.isArray(entry))
            throw new Error('Invalid material rule');
        const rule = entry;
        if (Object.keys(rule).some(key => !['kind', 'state', 'color', 'scale'].includes(key)))
            throw new Error('Unsupported material field');
        if (!('kind' in rule) && !('state' in rule))
            throw new Error('Material rule needs a kind or state');
        for (const key of ['kind', 'state']) {
            const text = rule[key];
            if (key in rule && (typeof text !== 'string' || !text.trim() || text.length > 200))
                throw new Error('Invalid material filter');
        }
        if (typeof rule.color !== 'string' || !/^#[\da-fA-F]{6}$/.test(rule.color))
            throw new Error('Invalid material color');
        if (typeof rule.scale !== 'number' || !Number.isFinite(rule.scale) || rule.scale < 0.5 || rule.scale > 2)
            throw new Error('Invalid material scale');
        return { ...(typeof rule.kind === 'string' ? { kind: rule.kind } : {}), ...(typeof rule.state === 'string' ? { state: rule.state } : {}), color: rule.color, scale: rule.scale };
    });
}
export function applyMaterials(scene, rules) {
    const colors = new Map();
    const marks = scene.marks.map(mark => {
        const rule = rules.find(candidate => (candidate.kind === undefined || candidate.kind === mark.node.kind) &&
            (candidate.state === undefined || candidate.state === mark.node.state));
        if (rule)
            colors.set(mark.node.id, rule.color);
        return { ...mark, r: mark.r * (rule?.scale ?? 1) };
    });
    const byId = new Map(marks.map(mark => [mark.node.id, mark]));
    return { scene: { ...scene, marks, links: scene.links.map(link => ({ ...link, from: byId.get(link.from.node.id), to: byId.get(link.to.node.id) })) }, colors };
}
