import { type Edge, type Graph } from './model.js';
export type AggregateBy = 'group' | 'kind' | 'state' | 'group-kind' | 'group-state';
export type AggregateResult = {
    graph: Graph;
    members: Map<string, string[]>;
    states: Map<string, Record<string, number>>;
    weights: Map<Edge, number>;
    internal: Map<string, number>;
};
/** Collapse nodes into deterministic clusters while retaining membership and edge multiplicity. */
export declare function aggregate(graph: Graph, by: AggregateBy): AggregateResult;
