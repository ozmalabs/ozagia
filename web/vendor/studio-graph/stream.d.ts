import { type Snapshot } from './aperture.js';
import type { Edge, Node } from './model.js';
/** A revisioned, owner-filtered delta. It carries no authorization beyond its source snapshot. */
export type GraphDelta = {
    source: string;
    apertureId: string;
    scope: string;
    generation: number;
    baseRevision: number;
    revision: number;
    upsertNodes: Node[];
    removeNodeIds: string[];
    addEdges: Edge[];
    removeEdges: Edge[];
};
/** Applies only contiguous deltas to an admitted snapshot; refusal drops the unsafe base. */
export declare class GraphStream {
    private snapshot?;
    current(): Snapshot | undefined;
    clear(): void;
    accept(snapshot: Snapshot): Snapshot;
    patch(delta: GraphDelta): Snapshot;
}
