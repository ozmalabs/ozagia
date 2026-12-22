import type { Scene } from './model.js';
export type Behavior = {
    metric: 'running' | 'queued' | 'attempts';
    threshold: number;
    color: string;
    scale: number;
};
/** Reject the entire document on a malformed or unsupported condition. */
export declare function parseBehaviors(value: unknown): Behavior[];
/** Apply the first matching rule per node without mutating the source scene. */
export declare function applyBehaviors(scene: Scene, rules: readonly Behavior[]): {
    scene: Scene;
    colors: Map<string, string>;
};
