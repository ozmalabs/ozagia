import type { Mark, Scene } from './model.js';
import type { Paint } from './canvas.js';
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
/** Returns visible marks, or null to request a complete Canvas redraw. */
export declare function paintGpu(canvas: HTMLCanvasElement, scene: Scene, options: Paint): Mark[] | null;
export declare function releaseGpu(canvas: HTMLCanvasElement): void;
