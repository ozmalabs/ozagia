import { aggregate } from './aggregate.js';
/**
 * Select a representation using node count and zoom. At zoom 1, graphs with
 * at most 40 nodes are detail, 41–160 are grouped, and larger graphs are an
 * overview. Zoom scales those density bands linearly: zooming in eventually
 * reaches detail. A 10% hysteresis band around each boundary prevents jitter;
 * when `previous` is supplied, the current level is retained until the
 * relevant boundary is crossed by that margin. Invalid counts/zooms are
 * treated as zero density (detail); invalid previous values are ignored.
 */
export function semanticLevel(count, zoom, previous) {
    const safeCount = Number.isFinite(count) && count > 0 ? count : 0;
    const validZoom = Number.isFinite(zoom) && zoom > 0;
    const safeZoom = validZoom ? zoom : 0;
    const density = !validZoom ? 0 : safeCount / safeZoom;
    const low = 40;
    const high = 160;
    const hysteresis = 0.1;
    if (previous === 'detail') {
        if (density <= low * (1 + hysteresis))
            return 'detail';
        return density <= high * (1 + hysteresis) ? 'groups' : 'overview';
    }
    if (previous === 'groups') {
        if (density < low * (1 - hysteresis))
            return 'detail';
        if (density > high * (1 + hysteresis))
            return 'overview';
        return 'groups';
    }
    if (previous === 'overview') {
        if (density > high * (1 - hysteresis))
            return 'overview';
        return density >= low * (1 - hysteresis) ? 'groups' : 'detail';
    }
    if (density <= low)
        return 'detail';
    if (density <= high)
        return 'groups';
    return 'overview';
}
/** Purely derive the requested aggregate representation; detail preserves the input graph. */
export function semanticGraph(graph, level) {
    if (level === 'detail')
        return null;
    if (level === 'overview')
        return aggregate(graph, 'group');
    if (level === 'groups')
        return aggregate(graph, 'group-kind');
    throw new Error('Unsupported semantic level');
}
