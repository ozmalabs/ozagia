import { type Snapshot } from './aperture.js';
import type { Mark } from './model.js';
/** Screen-space, short-lived activity rings from positively observed graph changes. */
export declare class Timeline {
    private previous?;
    private pulses;
    private identity?;
    observe(snapshot: Snapshot, nowMs: number): void;
    clear(): void;
    active(nowMs: number): boolean;
    paint(canvas: HTMLCanvasElement, marks: readonly Mark[], nowMs: number, durationMs: number, color: string): void;
}
