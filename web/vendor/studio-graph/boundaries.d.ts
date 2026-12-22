import type { Mark } from './model.js';
export type Boundary = {
    path: string;
    depth: number;
    points: {
        x: number;
        y: number;
    }[];
    count: number;
};
/** Build bounded convex outlines for the authored region paths represented by marks. */
export declare function hierarchy(marks: readonly Mark[], regions: ReadonlyMap<string, string>): Boundary[];
/** Paint the region hierarchy in canvas logical coordinates, without affecting the backing canvas. */
export declare function paintBoundaries(canvas: HTMLCanvasElement, marks: readonly Mark[], regions: ReadonlyMap<string, string>): void;
