import type { Program } from './model.js';
/** Radial cluster layout. Group centers occupy a ring; members fill deterministic concentric arcs. */
export declare const orbit: Program;
/** Left-to-right longest-path ranks; strongly connected regions are safely condensed as one rank. */
export declare const layers: Program;
/** Dense row-major group tiles that use the complete requested area. */
export declare const matrix: Program;
