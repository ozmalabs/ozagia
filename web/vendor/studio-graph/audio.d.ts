import type { Snapshot } from './aperture.js';
export type Cue = {
    id: string;
    frequency: number;
    pan: number;
    duration: number;
    kind: string;
};
/** Map positively observed graph transitions to bounded, deterministic audio cues. */
export declare function cues(before: Snapshot | undefined, after: Snapshot): Cue[];
