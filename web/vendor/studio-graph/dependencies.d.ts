import { type Graph, type Options, type Scene } from './model.js';
/** Keep the cycle-safe ranks of layers, then order neighbors by their average position. */
export declare function dependencies(graph: Graph, options: Options): Scene;
