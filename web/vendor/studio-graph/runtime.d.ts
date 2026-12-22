import { type Snapshot } from './aperture.js';
import { type Experience } from './experience.js';
import type { Options, Scene } from './model.js';
/** Admit a detached snapshot before comparing or presenting any of its graph data. */
export declare function present(input: Snapshot, experience: Experience, options: Options, previous?: Snapshot): {
    snapshot: Snapshot;
    scene: Scene;
    changed: Set<string>;
};
