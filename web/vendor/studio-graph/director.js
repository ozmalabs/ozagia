import { transitions } from './transitions.js';
/** Select the most significant positively observed change that is still visible. */
export function focusEvent(before, after, scene) {
    const visible = new Set(scene.marks.map(mark => mark.node.id));
    const priority = { state: 0, activity: 1, appeared: 2, linked: 3 };
    return transitions(before, after)
        .filter(event => visible.has(event.id))
        .sort((a, b) => priority[a.kind] - priority[b.kind] || a.id.localeCompare(b.id))[0]?.id;
}
/** Camera offset which places a scene mark at the viewport center, matching paint(). */
export function targetCamera(scene, id, width, height, zoom) {
    if (![scene.width, scene.height, width, height, zoom].every(Number.isFinite) ||
        scene.width <= 0 || scene.height <= 0 || width <= 0 || height <= 0 || zoom <= 0)
        return undefined;
    const mark = scene.marks.find(item => item.node.id === id);
    if (!mark || !Number.isFinite(mark.x) || !Number.isFinite(mark.y))
        return undefined;
    const scale = Math.min(width / scene.width, height / scene.height) * zoom;
    if (!Number.isFinite(scale))
        return undefined;
    return { zoom, x: -(mark.x - scene.width / 2) * scale, y: -(mark.y - scene.height / 2) * scale };
}
/** Smoothly interpolate camera offsets and zoom with clamped smoothstep progress. */
export function easeCamera(from, to, t) {
    if (![from.zoom, from.x, from.y, to.zoom, to.x, to.y, t].every(Number.isFinite) || from.zoom <= 0 || to.zoom <= 0) {
        throw new Error('Invalid camera easing input');
    }
    const p = Math.max(0, Math.min(1, t));
    const eased = p * p * (3 - 2 * p);
    const lerp = (a, b) => a + (b - a) * eased;
    return { zoom: lerp(from.zoom, to.zoom), x: lerp(from.x, to.x), y: lerp(from.y, to.y) };
}
