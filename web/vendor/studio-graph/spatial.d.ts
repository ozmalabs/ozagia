import { type Graph, type Options, type Scene } from './model.js';
export type Camera = {
    yaw?: number;
    pitch?: number;
    distance?: number;
};
/** Place graph nodes on a deterministic group-organized sphere and project them into the viewport. */
export declare function spatial(graph: Graph, options: Options, camera?: Camera): Scene;
