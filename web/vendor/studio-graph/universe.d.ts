import { type Snapshot } from './aperture.js';
/** Combine independent, fresh admitted observations into a namespaced offline view. */
export declare function composeSources(inputs: readonly Snapshot[]): Snapshot;
