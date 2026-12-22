const MAX_DEPTH = 4;
/** Build bounded convex outlines for the authored region paths represented by marks. */
export function hierarchy(marks, regions) {
    const groups = new Map();
    for (const mark of marks) {
        const raw = regions.get(mark.node.id);
        if (typeof raw !== 'string')
            continue;
        const parts = raw.split('/');
        if (parts.length < 1 || parts.length > MAX_DEPTH || parts.some(p => !p.trim()))
            continue;
        for (let i = 1; i <= parts.length; i++) {
            const path = parts.slice(0, i).join('/');
            let group = groups.get(path);
            if (!group)
                groups.set(path, group = []);
            group.push(mark);
        }
    }
    const result = [];
    for (const [path, group] of groups) {
        const points = [];
        for (const m of group) {
            if (![m.x, m.y, m.r].every(Number.isFinite) || m.r < 0)
                continue;
            // Eight samples conservatively approximate each circular mark; padding leaves a visible margin.
            const radius = (m.r + 8 + (MAX_DEPTH - path.split('/').length) * 12) / Math.cos(Math.PI / 8);
            for (let i = 0; i < 8; i++) {
                const a = (Math.PI * 2 * i) / 8;
                points.push({ x: m.x + Math.cos(a) * radius, y: m.y + Math.sin(a) * radius });
            }
        }
        if (!points.length)
            continue;
        points.sort((a, b) => a.x - b.x || a.y - b.y);
        const cross = (o, a, b) => (a.x - o.x) * (b.y - o.y) - (a.y - o.y) * (b.x - o.x);
        const lower = [];
        for (const p of points) {
            while (lower.length > 1 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0)
                lower.pop();
            lower.push(p);
        }
        const upper = [];
        for (let i = points.length - 1; i >= 0; i--) {
            const p = points[i];
            while (upper.length > 1 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0)
                upper.pop();
            upper.push(p);
        }
        lower.pop();
        upper.pop();
        result.push({ path, depth: path.split('/').length, points: lower.concat(upper), count: group.length });
    }
    return result;
}
/** Paint the region hierarchy in canvas logical coordinates, without affecting the backing canvas. */
export function paintBoundaries(canvas, marks, regions) {
    const ctx = canvas.getContext('2d');
    if (!ctx)
        return;
    const bounds = hierarchy(marks, regions);
    ctx.save();
    const sx = canvas.width / (canvas.clientWidth || canvas.width || 1), sy = canvas.height / (canvas.clientHeight || canvas.height || 1);
    ctx.scale(sx, sy);
    for (const b of bounds) {
        const hue = (b.path.split('/').reduce((n, s) => n + Array.from(s).reduce((a, c) => a + c.charCodeAt(0), 0), 0) * 47) % 360;
        ctx.beginPath();
        b.points.forEach((p, i) => i ? ctx.lineTo(p.x, p.y) : ctx.moveTo(p.x, p.y));
        ctx.closePath();
        ctx.fillStyle = `hsla(${hue},65%,55%,${0.025 + b.depth * 0.012})`;
        ctx.strokeStyle = `hsla(${hue},58%,48%,${0.3 + b.depth * 0.08})`;
        ctx.lineWidth = 1.5;
        ctx.fill();
        ctx.stroke();
        const top = b.points.reduce((a, p) => p.y < a.y ? p : a, b.points[0]);
        ctx.font = '12px sans-serif';
        ctx.fillStyle = `hsla(${hue},55%,80%,0.95)`;
        ctx.fillText(b.path, top.x + 5, top.y + 14);
    }
    ctx.restore();
}
