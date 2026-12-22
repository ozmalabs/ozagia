import type { Scene } from './model.js';
/** Decorate a scene with workload cues derived only from metrics present on its marks. */
export declare function workload(scene: Scene): {
    scene: Scene;
    colors: Map<string, string>;
    particles: Map<string, number>;
};
