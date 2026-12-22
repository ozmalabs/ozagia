import { type Experience } from './experience.js';
import { type MaterialRule } from './material.js';
export type Preset = {
    schema: 'ozma.graph-preset/v1';
    name: string;
    experience: Experience;
    materials?: MaterialRule[];
};
export declare function parsePreset(text: string): Preset;
export declare function serializePreset(preset: Preset): string;
