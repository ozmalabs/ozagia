import { spatial } from './spatial.js';
import type { Graph, Options, Scene } from './model.js';
/** Portable, serializable instructions for composing a graph view. */
export type Experience = {
    schema: 'ozma.experience/v1';
    layout: 'orbit' | 'layers' | 'matrix' | 'spatial' | 'dependencies';
    nodeKinds?: string[];
    style: 'stars' | 'tiles' | 'paths';
    grouping?: 'group' | 'kind' | 'state' | 'none';
    palette?: Record<string, string>;
};
/** Resolve a portable experience into geometry. Style and palette remain declarative paint hints. */
export declare function compose(graph: Graph, experience: Experience, options: Options, camera?: Parameters<typeof spatial>[2]): Scene;
