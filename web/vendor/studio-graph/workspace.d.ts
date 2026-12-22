import { type Preset } from './preset.js';
import type { Experience } from './experience.js';
import { type Shot } from './choreography.js';
import { type Environment } from './world.js';
/** Pan offsets use fractions of the fitted scene, independent of screen size. */
export type Workspace = {
    schema: 'ozma.workspace/v1';
    preset: Preset;
    comparison: Experience['layout'] | null;
    shots?: Shot[];
    environment?: Environment;
    camera: {
        zoom: number;
        panX: number;
        panY: number;
        yaw: number;
        pitch: number;
    };
};
export declare function parseWorkspace(text: string): Workspace;
export declare function serializeWorkspace(value: Workspace): string;
