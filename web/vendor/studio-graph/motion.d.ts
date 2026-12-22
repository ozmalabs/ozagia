import { type Snapshot } from './aperture.js';
/** Keys for edges positively observed for the first time in a fresh forward snapshot. */
export declare function newLinks(before: Snapshot | undefined, after: Snapshot): Set<string>;
/** Interpolate a point along a quadratic or cubic Bezier curve. */
export declare function pointOnCurve(points: readonly {
    x: number;
    y: number;
}[], t: number): {
    x: number;
    y: number;
};
