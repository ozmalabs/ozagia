import { type Snapshot } from './aperture.js';
import type { Scene } from './model.js';
export type Shot = {
    zoom: number;
    panX: number;
    panY: number;
    yaw: number;
    pitch: number;
    seconds: number;
};
/** Return visible links newly observed or activated by a visible endpoint. */
export declare function observedFlows(before: Snapshot | undefined, after: Snapshot, scene: Scene): Set<string>;
export declare function parseShots(value: unknown): Shot[];
export declare function shotAt(shots: readonly Shot[], seconds: number): Shot | undefined;
