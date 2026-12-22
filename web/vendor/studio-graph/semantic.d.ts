import { type AggregateResult } from './aggregate.js';
import type { Graph } from './model.js';
export type SemanticLevel = 'overview' | 'groups' | 'detail';
/**
 * Select a representation using node count and zoom. At zoom 1, graphs with
 * at most 40 nodes are detail, 41–160 are grouped, and larger graphs are an
 * overview. Zoom scales those density bands linearly: zooming in eventually
 * reaches detail. A 10% hysteresis band around each boundary prevents jitter;
 * when `previous` is supplied, the current level is retained until the
 * relevant boundary is crossed by that margin. Invalid counts/zooms are
 * treated as zero density (detail); invalid previous values are ignored.
 */
export declare function semanticLevel(count: number, zoom: number, previous?: SemanticLevel): SemanticLevel;
/** Purely derive the requested aggregate representation; detail preserves the input graph. */
export declare function semanticGraph(graph: Graph, level: SemanticLevel): AggregateResult | null;
