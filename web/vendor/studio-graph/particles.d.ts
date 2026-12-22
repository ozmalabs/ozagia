import type { Mark } from './model.js';
export type Particle = {
    x: number;
    y: number;
    radius: number;
    phase: number;
    speed: number;
    orbit: number;
};
/** Build a stable set of orbit parameters only for marks with measured running work. */
export declare function particleGeometry(marks: readonly Mark[]): Particle[];
/** Paint worker activity onto an independent, transparent WebGL2 canvas. */
export declare function paintParticles(canvas: HTMLCanvasElement, marks: readonly Mark[], timeSeconds: number): number;
export declare function releaseParticles(canvas: HTMLCanvasElement): void;
