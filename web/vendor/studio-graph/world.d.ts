import type { Mark, Scene } from './model.js';
import type { Camera, Paint } from './canvas.js';
type Angle = {
    yaw: number;
    pitch: number;
};
export declare function projectWorld(scene: Scene, width: number, height: number, camera: Camera, angle: Angle): Mark[];
export declare function releaseWorld(canvas: HTMLCanvasElement): void;
export declare function paintWorld(canvas: HTMLCanvasElement, scene: Scene, options: Paint, angle: Angle): Mark[] | null;
export {};
