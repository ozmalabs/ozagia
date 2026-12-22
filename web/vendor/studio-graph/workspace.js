import { parsePreset, serializePreset } from './preset.js';
import { compose } from './experience.js';
import { parseShots } from './choreography.js';
import { parseEnvironment } from './world.js';
import { parseBehaviors } from './behaviors.js';
function exact(value, keys) {
    if (!value || typeof value !== 'object' || Array.isArray(value) ||
        Object.keys(value).length !== keys.length || keys.some(key => !Object.hasOwn(value, key))) {
        throw new Error('Invalid workspace fields');
    }
}
function checkCamera(c) {
    exact(c, ['zoom', 'panX', 'panY', 'yaw', 'pitch']);
    if (!Object.values(c).every(Number.isFinite) || c.zoom < 1 || c.zoom > 100 ||
        Math.abs(c.panX) > 100 || Math.abs(c.panY) > 100 || Math.abs(c.yaw) > 2 * Math.PI || Math.abs(c.pitch) > 1.56)
        throw Error('Invalid camera');
}
export function parseWorldView(raw, capabilities) {
    exact(raw, ['schema', 'revision', 'required', 'camera', 'environment']);
    const v = raw;
    if (v.schema !== 'org.ozma.world-view/1' || v.revision !== 1 || !Array.isArray(v.required) || v.required.length !== 2 ||
        !v.required.includes('camera/v1') || !v.required.includes('environment/v1') || !v.required.every(x => capabilities.has(x)))
        throw Error('Unsupported world view');
    checkCamera(v.camera);
    if (!v.environment)
        throw Error('Missing environment');
    return { ...v, required: ['camera/v1', 'environment/v1'], camera: { ...v.camera }, environment: parseEnvironment(v.environment) };
}
function named(items, max) {
    if (!Array.isArray(items) || items.length > max || items.some(s => typeof s?.name !== 'string' || !s.name.trim() || s.name.length > 80) || new Set(items.map(s => s.name)).size !== items.length)
        throw Error('Invalid names');
}
export function parseWorkspace(text) {
    if (typeof text !== 'string' || text.length > 300 * 1024)
        throw new Error('Invalid workspace size');
    const value = JSON.parse(text);
    const hasShots = value != null && Object.hasOwn(value, 'shots');
    const hasEnvironment = value != null && Object.hasOwn(value, 'environment');
    const optional = ['shots', 'environment', 'scenes', 'landmarks', 'behaviors', 'timeline', 'comparisonCamera'].filter(k => value && Object.hasOwn(value, k));
    exact(value, ['schema', 'preset', 'comparison', 'camera', ...optional]);
    if (value.timeline !== undefined) {
        const t = value.timeline;
        exact(t, ['enabled', 'duration', 'color']);
        if (typeof t.enabled !== 'boolean' || !Number.isInteger(t.duration) || t.duration < 100 || t.duration > 3000 || typeof t.color !== 'string' || !/^#[a-f0-9]{6}$/i.test(t.color))
            throw Error('Invalid timeline');
    }
    if (value.behaviors !== undefined)
        value.behaviors = parseBehaviors(value.behaviors);
    if (value.landmarks !== undefined) {
        named(value.landmarks, 64);
        for (const l of value.landmarks) {
            exact(l, ['name', 'region', 'binding', 'id', 'x', 'y', 'z']);
            if (typeof l.region !== 'string' || l.region.length > 80)
                throw Error('Invalid region');
            if (![l.id, l.binding].every(x => typeof x === 'string' && x.length > 0 && x.length <= 4096) || ![l.x, l.y, l.z].every(n => Number.isFinite(n) && Math.abs(n) <= 1))
                throw Error('Invalid landmark');
        }
    }
    if (hasEnvironment)
        value.environment = parseEnvironment(value.environment);
    if (hasShots)
        value.shots = parseShots(value.shots);
    if (value.schema !== 'ozma.workspace/v1')
        throw new Error('Unsupported workspace schema');
    value.preset = parsePreset(JSON.stringify(value.preset));
    if (value.comparison !== null)
        compose({ nodes: [], edges: [] }, { ...value.preset.experience, layout: value.comparison }, { width: 1, height: 1 });
    checkCamera(value.camera);
    if (value.comparisonCamera !== undefined) {
        if (!value.comparison)
            throw Error('Comparison camera requires a second view');
        checkCamera(value.comparisonCamera);
    }
    if (value.scenes !== undefined) {
        named(value.scenes, 12);
        for (const cut of value.scenes) {
            exact(cut, ['name', 'view', 'layout', 'comparison', 'depth']);
            if (typeof cut.depth !== 'boolean' || !cut.layout)
                throw Error('Invalid scene');
            for (const layout of [cut.layout, cut.comparison])
                if (layout !== null)
                    compose({ nodes: [], edges: [] }, { ...value.preset.experience, layout }, { width: 1, height: 1 });
            cut.view = parseWorldView(cut.view, new Set(['camera/v1', 'environment/v1']));
        }
    }
    return value;
}
export function serializeWorkspace(value) {
    serializePreset(value.preset);
    const text = JSON.stringify(value);
    parseWorkspace(text);
    return text;
}
export const worldRequirements = ['landmarks/v1', 'materials/v1', 'scenes/v1'];
export function parseAuthoredWorld(raw, supported) {
    exact(raw, ['schema', 'revision', 'required', 'landmarks', 'materials', 'scenes']);
    const v = raw;
    if (v.schema !== 'org.ozma.authored-world/1' || v.revision !== 1 || !Array.isArray(v.required) || v.required.length !== 3 ||
        !worldRequirements.every((k, i) => supported.has(k) && v.required[i] === k) || ![v.landmarks, v.materials, v.scenes].every(Array.isArray))
        throw Error('Invalid authored world');
    const parsed = parseWorkspace(JSON.stringify({ schema: 'ozma.workspace/v1', comparison: null, camera: { zoom: 1, panX: 0, panY: 0, yaw: 0, pitch: 0 },
        preset: { schema: 'ozma.graph-preset/v1', name: 'World', experience: { schema: 'ozma.experience/v1', layout: 'spatial', style: 'stars' } },
        landmarks: v.landmarks, behaviors: v.materials, scenes: v.scenes }));
    return { ...v, required: [...worldRequirements], landmarks: parsed.landmarks, materials: parsed.behaviors, scenes: parsed.scenes };
}
