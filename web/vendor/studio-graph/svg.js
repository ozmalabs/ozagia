const esc = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' })[c]);
// Restrict paint to CSS color forms that cannot introduce declarations or resource URLs.
const color = (value, fallback) => typeof value === 'string' &&
    (/^#[\da-f]{3,8}$/i.test(value) || /^(?:rgb|rgba|hsl|hsla)\([\d.%\s,+-]+\)$/i.test(value) || /^[a-z]{1,24}$/i.test(value))
    ? value : fallback;
/** Render a portable, self-contained dark SVG scene. */
export function renderSvg(scene, experience, overrides) {
    const valid = (point) => Number.isFinite(point.x) && Number.isFinite(point.y);
    if (!scene.marks.every(valid) || !scene.links.every(l => valid(l.from) && valid(l.to)))
        throw new Error('Invalid scene coordinates');
    const width = Math.max(1, Number.isFinite(scene.width) ? scene.width : 1);
    const height = Math.max(1, Number.isFinite(scene.height) ? scene.height : 1);
    const palette = experience?.palette ?? {};
    const states = [...new Set(scene.marks.map(m => m.node.state || 'default'))];
    const fills = new Map(states.map((s, i) => [s, color(palette[s], ['#63e6ff', '#c792ff', '#ffbd6b', '#6ee7a8'][i % 4])]));
    const title = `Studio graph — ${scene.marks.length} nodes, ${scene.links.length} links`;
    const links = experience.style === 'tiles' ? '' : scene.links.map((l, i) => `<path id="edge-${i}" d="M ${l.from.x} ${l.from.y} L ${l.to.x} ${l.to.y}" fill="none" stroke="#8ca3c6" stroke-opacity=".27" stroke-width="1.2"/>`).join('');
    const marks = scene.marks.map((m, i) => {
        const state = m.node.state || 'default', fill = color(overrides?.get(m.node.id), fills.get(state));
        const r = Math.max(1, Number.isFinite(m.r) ? m.r : 1);
        const label = esc(m.node.label), detail = esc(m.node.kind);
        const shape = experience.style === 'tiles'
            ? `<rect x="${m.x - r}" y="${m.y - r}" width="${2 * r}" height="${2 * r}" fill="${fill}"/>`
            : `<circle cx="${m.x}" cy="${m.y}" r="${r * 1.8}" fill="${fill}" opacity=".12" filter="url(#glow)"/><circle cx="${m.x}" cy="${m.y}" r="${r}" fill="${fill}" stroke="#e6f7ff" stroke-opacity=".8" stroke-width=".8"/>`;
        const text = experience.style === 'tiles' || scene.marks.length > 80 ? '' : `<text fill="#e6f7ff" font-size="11" x="${m.x}" y="${m.y + r + 14}" text-anchor="middle">${label}</text>`;
        return `<g class="node" id="node-${i}"><title>${label} — ${esc(state)} · ${detail}</title>${shape}${text}</g>`;
    }).join('');
    return `<svg xmlns="http://www.w3.org/2000/svg" role="img" aria-labelledby="title desc" viewBox="0 0 ${width} ${height}" width="${width}" height="${height}"><title id="title">${esc(title)}</title><desc id="desc">Interactive-free graph visualization with ${scene.marks.length} nodes and ${scene.links.length} links.</desc><defs><radialGradient id="bg"><stop stop-color="#14243d"/><stop offset="1" stop-color="#080d18"/></radialGradient><filter id="glow" x="-100%" y="-100%" width="300%" height="300%"><feGaussianBlur stdDeviation="4"/></filter></defs><rect width="100%" height="100%" fill="url(#bg)"/>${links}${marks}</svg>`;
}
