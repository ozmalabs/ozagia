import type { Mark, Scene } from './model.js';
import type { Camera, Paint } from './canvas.js';
type Angle = {
    yaw: number;
    pitch: number;
};
export type WorldAnchors = ReadonlyMap<string, {
    x: number;
    y: number;
    z: number;
}>;
export type Environment = {
    background: string;
    light: number;
    haze: number;
};
export declare function parseEnvironment(value: unknown): Environment;
export declare function worldAnchor(id: string): {
    x: number;
    y: number;
    z: number;
};
/** Invert the projection at constant camera depth; stop at the authored cube. */
export declare function dragAnchor(origin: {
    x: number;
    y: number;
    z: number;
}, dx: number, dy: number, width: number, height: number, zoom: number, angle: Angle): {
    x: number;
    y: number;
    z: number;
};
export declare function setWorldAnchor(id: string, position: {
    x: number;
    y: number;
    z: number;
} | null): void;
export declare function projectWorld(scene: Scene, width: number, height: number, camera: Camera, angle: Angle, environment?: Environment, anchors?: WorldAnchors): Mark[];
export declare function releaseWorld(canvas: HTMLCanvasElement): void;
export declare function paintWorld(canvas: HTMLCanvasElement, scene: Scene, options: Paint, angle: Angle, environment?: Environment, anchors?: WorldAnchors): Mark[] | null;
export {};
