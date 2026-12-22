/** Data in, geometry out. IDs are opaque and stable across revisions of a source. */
export declare const resourceFields: readonly ["thread_cpu_ns", "process_peak_rss_bytes", "gpu_memory_bytes", "input_tokens", "output_tokens"];
export type Resources = Record<typeof resourceFields[number], number | null>;
export type Node = {
    id: string;
    label: string;
    kind: string;
    state?: string;
    group?: string;
    seq?: number;
    detail?: string;
    resources?: Resources;
    metrics?: {
        running: number;
        queued: number;
        attempts: number;
    };
};
export type Edge = {
    source: string;
    target: string;
    kind: string;
};
export type Graph = {
    nodes: Node[];
    edges: Edge[];
};
export type Mark = {
    node: Node;
    x: number;
    y: number;
    r: number;
};
export type Scene = {
    marks: Mark[];
    links: {
        from: Mark;
        to: Mark;
        edge: Edge;
    }[];
    width: number;
    height: number;
};
export type Options = {
    width: number;
    height: number;
    groupBy?: (node: Node) => string;
};
export type Program = (graph: Graph, options: Options) => Scene;
export declare function validate(graph: Graph): Graph;
/** Initial snapshots are quiet. Sequence numbers belong to individual nodes, not a global clock. */
export declare function changes(before: Graph | null, after: Graph): Set<string>;
export declare function subset(graph: Graph, predicate: (node: Node) => boolean): Graph;
