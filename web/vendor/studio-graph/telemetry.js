/** Decorate a scene with workload cues derived only from metrics present on its marks. */
export function workload(scene) {
    const colors = new Map();
    const particles = new Map();
    const marks = scene.marks.map(mark => {
        const metrics = mark.node.metrics;
        if (!metrics)
            return mark;
        const active = metrics.running + metrics.queued;
        colors.set(mark.node.id, active === 0 ? '#789abb' : active < 3 ? '#65ecdf' : active < 6 ? '#ffc471' : '#ff817d');
        if (metrics.running > 0)
            particles.set(mark.node.id, Math.min(6, metrics.running));
        return { ...mark, r: mark.r * (1 + Math.min(1, active / 10)) };
    });
    const byId = new Map(marks.map(mark => [mark.node.id, mark]));
    return {
        scene: { ...scene, marks, links: scene.links.map(link => ({ ...link, from: byId.get(link.from.node.id), to: byId.get(link.to.node.id) })) },
        colors,
        particles,
    };
}
