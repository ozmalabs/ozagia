import { pointOnCurve } from './motion.js';
/** Paint a single frame. The host owns time, input handling and the data source. */
export function paint(canvas, scene, options) {
    const c = canvas.getContext('2d');
    if (!c)
        return [];
    const { width, height } = canvas.getBoundingClientRect();
    const ratio = Math.min(window.devicePixelRatio || 1, options.quality === 'economy' ? 1 : 2);
    if (canvas.width !== Math.round(width * ratio))
        canvas.width = Math.round(width * ratio);
    if (canvas.height !== Math.round(height * ratio))
        canvas.height = Math.round(height * ratio);
    c.setTransform(ratio, 0, 0, ratio, 0, 0);
    c.clearRect(0, 0, width, height);
    const { camera, style, color, selected, highlight, changed, pulse = 0, newLinks } = options;
    const scale = Math.min(width / scene.width, height / scene.height) * camera.zoom;
    const positions = new Map();
    const near = new Set([selected]);
    for (const m of scene.marks)
        positions.set(m.node.id, { node: m.node,
            x: (m.x - scene.width / 2) * scale + width / 2 + camera.x,
            y: (m.y - scene.height / 2) * scale + height / 2 + camera.y,
            r: Math.max(1.6, Math.min(style === 'tiles' ? 22 : 10, m.r * scale)) });
    if (style !== 'tiles')
        for (const { from, to, edge } of scene.links) {
            const a = positions.get(from.node.id);
            const b = positions.get(to.node.id);
            const focus = selected === a.node.id || selected === b.node.id;
            if (focus) {
                near.add(a.node.id);
                near.add(b.node.id);
            }
            if (!options.linksPainted) {
                c.globalAlpha = focus ? 1 : selected ? .09 : style === 'stars' ? .36 : .65;
                c.strokeStyle = focus ? '#efffff' : options.linkColor?.(edge.kind, b.node) ?? color(b.node);
                c.lineWidth = focus ? 1.8 : .85;
                c.beginPath();
                c.moveTo(a.x, a.y);
                if (style === 'stars') {
                    c.quadraticCurveTo((a.x + b.x) / 2 + (b.y - a.y) * .16, (a.y + b.y) / 2 - (b.x - a.x) * .16, b.x, b.y);
                }
                else {
                    const mid = (a.x + b.x) / 2;
                    c.bezierCurveTo(mid, a.y, mid, b.y, b.x, b.y);
                    const sign = Math.sign(b.x - a.x) || 1;
                    c.moveTo(b.x - sign * (b.r + 6), b.y - 3);
                    c.lineTo(b.x - sign * b.r, b.y);
                    c.lineTo(b.x - sign * (b.r + 6), b.y + 3);
                }
                c.stroke();
            }
            if (pulse > 0 && newLinks?.has(JSON.stringify([edge.source, edge.target, edge.kind]))) {
                const t = 1 - Math.max(0, Math.min(1, pulse));
                const point = style === 'stars'
                    ? pointOnCurve([a, { x: (a.x + b.x) / 2 + (b.y - a.y) * .16, y: (a.y + b.y) / 2 - (b.x - a.x) * .16 }, b], t)
                    : pointOnCurve([a, { x: (a.x + b.x) / 2, y: a.y }, { x: (a.x + b.x) / 2, y: b.y }, b], t);
                c.globalAlpha = pulse;
                c.fillStyle = '#efffff';
                c.shadowColor = '#efffff';
                c.shadowBlur = 8;
                c.beginPath();
                c.arc(point.x, point.y, 2.5, 0, Math.PI * 2);
                c.fill();
                c.shadowBlur = 0;
            }
        }
    const marks = [...positions.values()];
    const labels = [];
    for (const m of marks) {
        const { node, x, y, r } = m;
        if (x < -30 || x > width + 30 || y < -30 || y > height + 30)
            continue;
        const active = selected === node.id;
        const match = highlight?.has(node.id);
        c.globalAlpha = active || match ? 1 : highlight || (selected && !near.has(node.id)) ? .22 : 1;
        if (!options.overlayOnly) {
            c.fillStyle = color(node);
            c.shadowColor = color(node);
            c.shadowBlur = style === 'stars' && marks.length < 1500 && (!options.quality || options.quality === 'full') ? 10 : 0;
            if (style === 'tiles')
                c.fillRect(x - r, y - r, 2 * r, 2 * r);
            else {
                c.beginPath();
                c.arc(x, y, r, 0, Math.PI * 2);
                c.fill();
            }
            c.shadowBlur = 0;
        }
        const count = options.particles?.get(node.id) ?? 0;
        if (count && options.quality !== 'economy') {
            c.fillStyle = color(node);
            for (let i = 0; i < count; i++) {
                const angle = i * Math.PI / 3 - Math.PI / 2;
                c.beginPath();
                c.arc(x + Math.cos(angle) * (r + 7), y + Math.sin(angle) * (r + 7), 1.6, 0, 2 * Math.PI);
                c.fill();
            }
        }
        if (active || match || (changed?.has(node.id) && pulse > 0)) {
            c.strokeStyle = active || match ? '#fff' : color(node);
            c.lineWidth = active ? 2 : 1;
            if (!active && !match)
                c.globalAlpha *= pulse;
            c.beginPath();
            c.arc(x, y, r + 4 + (active || match ? 0 : 18 * (1 - pulse)), 0, Math.PI * 2);
            c.stroke();
        }
        if (active || (style !== 'tiles' && options.quality !== 'economy' && (marks.length < 22 || near.has(node.id) ||
            (style === 'paths' && scale > .72) || (match && highlight && highlight.size <= 12))))
            labels.push(m);
    }
    c.globalAlpha = 1;
    c.font = '11px ui-monospace, monospace';
    const occupied = new Set();
    labels.sort((a, b) => Number(b.node.id === selected) - Number(a.node.id === selected));
    for (const m of labels) {
        const text = m.node.label.length > 23 ? m.node.label.slice(0, 22) + '…' : m.node.label;
        const w = c.measureText(text).width;
        const x = Math.max(5, Math.min(width - w - 5, m.x - w / 2));
        const y = Math.min(height - 6, m.y + m.r + 15);
        const key = `${Math.floor(m.x / 155)}:${Math.floor(y / 18)}`;
        if (occupied.has(key))
            continue;
        occupied.add(key);
        c.fillStyle = '#06111bef';
        c.fillRect(x - 3, y - 11, w + 6, 15);
        c.fillStyle = '#defbff';
        c.fillText(text, x, y);
    }
    return marks;
}
