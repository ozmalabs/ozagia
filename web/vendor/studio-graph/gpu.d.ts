import type { Mark, Scene } from './model.js';
import type { Paint } from './canvas.js';
export declare function gpuStats(canvas: HTMLCanvasElement): {
    uploads: number;
    partial: number;
    bytes: number;
};
/** The companion Canvas layer handles text, edges, rings and hit testing. */
export declare function gpuGeometry(canvas: HTMLCanvasElement, scene: Scene, options: Paint): {
    mark: {
        node: import("./model.js").Node;
        x: number;
        y: number;
        r: number;
    };
    color: string;
    alpha: number;
}[];
/** Batched line vertices in CSS-pixel coordinates; tiles intentionally have no edges. */
export declare function gpuEdgeGeometry(canvas: HTMLCanvasElement, scene: Scene, options: Paint, packed?: Float32Array): {
    x: number;
    y: number;
    color: string;
    alpha: number;
    width: number;
}[];
/** Returns visible marks, or null to request a complete Canvas redraw.
 * Supply a version to reuse immutable scene geometry; increment for in-place
 * changes to geometry, highlight membership or callback-produced colors. */
export declare function paintGpu(canvas: HTMLCanvasElement, scene: Scene, options: Paint, edges?: boolean, version?: number): Mark[] | null;
export declare function releaseGpu(canvas: HTMLCanvasElement): void;
