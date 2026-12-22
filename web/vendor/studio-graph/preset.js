import { compose } from './experience.js';
import { parseMaterials } from './material.js';
const MAX_TEXT = 256 * 1024;
const MAX_NAME = 200;
const MAX_ITEMS = 1000;
const safeColor = /^(?:#[\da-fA-F]{3,4}|#[\da-fA-F]{6}|#[\da-fA-F]{8}|(?:rgb|rgba|hsl|hsla)\([\d.% ,/+\-]+\)|[a-zA-Z]{1,32})$/;
function validate(value) {
    if (!value || typeof value !== 'object' || Array.isArray(value))
        throw new Error('Preset must be an object');
    const preset = value;
    if (Object.keys(preset).some(k => !['schema', 'name', 'experience', 'materials'].includes(k)))
        throw new Error('Unsupported preset field');
    if (preset.schema !== 'ozma.graph-preset/v1')
        throw new Error('Unsupported preset schema');
    if (typeof preset.name !== 'string' || !preset.name.trim() || preset.name.length > MAX_NAME)
        throw new Error('Invalid preset name');
    if (!preset.experience || typeof preset.experience !== 'object' || Array.isArray(preset.experience))
        throw new Error('Invalid experience');
    const exp = preset.experience;
    if (preset.materials !== undefined)
        parseMaterials(preset.materials);
    compose({ nodes: [], edges: [] }, exp, { width: 1, height: 1 });
    if (exp.nodeKinds && exp.nodeKinds.length > MAX_ITEMS)
        throw new Error('Too many node kinds');
    if (exp.palette) {
        const entries = Object.entries(exp.palette);
        if (entries.length > MAX_ITEMS || entries.some(([k, v]) => k.length > 200 || !safeColor.test(v)))
            throw new Error('Unsafe palette value');
    }
}
export function parsePreset(text) {
    if (typeof text !== 'string' || text.length > MAX_TEXT)
        throw new Error('Preset input is too large or invalid');
    const value = JSON.parse(text);
    validate(value);
    return value;
}
export function serializePreset(preset) {
    validate(preset);
    const text = JSON.stringify(preset);
    if (text.length > MAX_TEXT)
        throw new Error('Preset input is too large or invalid');
    return text;
}
