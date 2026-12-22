import { type Experience } from './experience.js';
export type Preset = {
    schema: 'ozma.graph-preset/v1';
    name: string;
    experience: Experience;
};
export declare function parsePreset(text: string): Preset;
export declare function serializePreset(preset: Preset): string;
