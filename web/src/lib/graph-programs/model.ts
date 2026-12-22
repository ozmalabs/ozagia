/** Data in, geometry out. IDs are opaque and stable across revisions of a source. */
export type Node = { id: string; label: string; kind: string; state?: string; group?: string; seq?: number; detail?: string };
export type Edge = { source: string; target: string; kind: string };
export type Graph = { nodes: Node[]; edges: Edge[] };
export type Mark = { node: Node; x: number; y: number; r: number };
export type Scene = { marks: Mark[]; links: { from: Mark; to: Mark; edge: Edge }[]; width: number; height: number };
export type Options = { width: number; height: number; groupBy?: (node: Node) => string };
export type Program = (graph: Graph, options: Options) => Scene;

export function validate(graph: Graph): Graph {
  const ids = new Set<string>();
  for (const n of graph.nodes) {
    if (!n.id || ids.has(n.id)) throw new Error('Missing or duplicate graph identity');
    ids.add(n.id);
  }
  for (const e of graph.edges) {
    if (!ids.has(e.source) || !ids.has(e.target)) throw new Error('Missing graph endpoint');
  }
  return graph;
}

/** Initial snapshots are quiet. Sequence numbers belong to individual nodes, not a global clock. */
export function changes(before: Graph | null, after: Graph): Set<string> {
  const delta = new Set<string>();
  if (!before) return delta;
  const old = new Map(before.nodes.map(n => [n.id, n]));
  for (const n of after.nodes) {
    const prev = old.get(n.id);
    if (!prev || prev.state !== n.state || prev.label !== n.label || prev.detail !== n.detail ||
        (n.seq ?? 0) > (prev.seq ?? 0)) delta.add(n.id);
  }
  const key = (e: Edge) => JSON.stringify([e.source, e.target, e.kind]);
  const edges = new Set(before.edges.map(key));
  for (const e of after.edges) if (!edges.has(key(e))) {
    delta.add(e.source);
    delta.add(e.target);
  }
  return delta;
}

export function subset(graph: Graph, predicate: (node: Node) => boolean): Graph {
  const nodes = graph.nodes.filter(predicate);
  const ids = new Set(nodes.map(n => n.id));
  return { nodes, edges: graph.edges.filter(e => ids.has(e.source) && ids.has(e.target)) };
}
