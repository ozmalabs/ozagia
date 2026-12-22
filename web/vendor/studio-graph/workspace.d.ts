import { type Preset } from './preset.js';
import type { Experience } from './experience.js';
import { type Shot } from './choreography.js';
import { type Environment } from './world.js';
import { type Behavior } from './behaviors.js';
type Camera = {
    zoom: number;
    panX: number;
    panY: number;
    yaw: number;
    pitch: number;
};
export type WorldView = {
    schema: 'org.ozma.world-view/1';
    revision: 1;
    required: ['camera/v1', 'environment/v1'];
    camera: Camera;
    environment: Environment;
};
type SceneCut = {
    name: string;
    view: WorldView;
    layout: Experience['layout'];
    comparison: Experience['layout'] | null;
    depth: boolean;
};
type Landmark = {
    name: string;
    region: string;
    id: string;
    binding: string;
    x: number;
    y: number;
    z: number;
};
/** Pan offsets use fractions of the fitted scene, independent of screen size. */
export type Workspace = {
    schema: 'ozma.workspace/v1';
    preset: Preset;
    comparison: Experience['layout'] | null;
    shots?: Shot[];
    environment?: Environment;
    camera: Camera;
    scenes?: SceneCut[];
    landmarks?: Landmark[];
    behaviors?: Behavior[];
};
export declare function parseWorldView(raw: unknown, capabilities: ReadonlySet<string>): WorldView;
export declare function parseWorkspace(text: string): Workspace;
export declare function serializeWorkspace(value: Workspace): string;
export {};
