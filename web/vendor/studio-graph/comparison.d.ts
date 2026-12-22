import { type Snapshot } from './aperture.js';
import { type Experience } from './experience.js';
import type { Options, Scene } from './model.js';
import type { Camera as SpatialCamera } from './spatial.js';
/** Compose two independent projections from one admitted, detached snapshot. */
export declare function compareViews(input: Snapshot, primary: Experience, secondary: Experience, options: Options, camera?: SpatialCamera): {
    primary: Scene;
    secondary: Scene;
    shared: Set<string>;
};
