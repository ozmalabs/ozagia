import type { Snapshot } from './aperture.js';
import type { Scene } from './model.js';
/** Pick the most important positively observed event in a fresh stream. */
export declare function significantEvent(before: Snapshot | undefined, after: Snapshot, scene: Scene): string | undefined;
export declare class QualityController {
    private quality;
    private high;
    private low;
    sample(ms: number): 'full' | 'balanced' | 'economy';
    reset(): void;
}
export declare function probeGpu(canvas: HTMLCanvasElement): {
    available: boolean;
    maxTextureSize: number;
    maxPointSize: number;
};
