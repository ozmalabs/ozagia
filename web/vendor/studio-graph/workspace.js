import { parsePreset, serializePreset } from './preset.js';
import { compose } from './experience.js';
import { parseShots } from './choreography.js';
import { parseEnvironment } from './world.js';
function exact(value, keys) {
    if (!value || typeof value !== 'object' || Array.isArray(value) ||
        Object.keys(value).length !== keys.length || keys.some(key => !Object.hasOwn(value, key))) {
        throw new Error('Invalid workspace fields');
    }
}
export function parseWorkspace(text) {
    if (typeof text !== 'string' || text.length > 300 * 1024)
        throw new Error('Invalid workspace size');
    const value = JSON.parse(text);
    const hasShots = value != null && Object.hasOwn(value, 'shots');
    const hasEnvironment = value != null && Object.hasOwn(value, 'environment');
    exact(value, ['schema', 'preset', 'comparison', 'camera', ...(hasShots ? ['shots'] : []), ...(hasEnvironment ? ['environment'] : [])]);
    if (hasEnvironment)
        value.environment = parseEnvironment(value.environment);
    if (hasShots)
        value.shots = parseShots(value.shots);
    if (value.schema !== 'ozma.workspace/v1')
        throw new Error('Unsupported workspace schema');
    value.preset = parsePreset(JSON.stringify(value.preset));
    if (value.comparison !== null)
        compose({ nodes: [], edges: [] }, { ...value.preset.experience, layout: value.comparison }, { width: 1, height: 1 });
    const c = value.camera;
    exact(c, ['zoom', 'panX', 'panY', 'yaw', 'pitch']);
    if (!Object.values(c).every(Number.isFinite) || c.zoom < 1 || c.zoom > 100 ||
        Math.abs(c.panX) > 100 || Math.abs(c.panY) > 100 || Math.abs(c.yaw) > 2 * Math.PI || Math.abs(c.pitch) > 1.56) {
        throw new Error('Invalid workspace camera');
    }
    return value;
}
export function serializeWorkspace(value) {
    serializePreset(value.preset);
    const text = JSON.stringify(value);
    parseWorkspace(text);
    return text;
}
