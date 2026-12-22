import type { Graph } from './model.js';
export type Snapshot = {
    source: string;
    revision: number;
    aperture: {
        id: string;
        generation: number;
        scope: string;
        omittedNodes: number | null;
        omittedEdges: number | null;
        stale: boolean;
    };
    graph: Graph;
};
/** Validate and detach an already owner-filtered snapshot. This makes no authorization claim. */
export declare function admit(snapshot: Snapshot): Snapshot;
