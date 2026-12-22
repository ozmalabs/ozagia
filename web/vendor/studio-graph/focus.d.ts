import { type Graph } from './model.js';
/** Keep a bounded, bidirectional breadth-first neighborhood around one node. */
export declare function focus(graph: Graph, center: string, depth: number, limit: number): {
    graph: Graph;
    omittedNodes: number;
    omittedEdges: number;
    truncated: boolean;
};
