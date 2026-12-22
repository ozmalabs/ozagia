import type { Snapshot } from './aperture.js';
import type { Camera } from './canvas.js';
import type { Scene } from './model.js';
/** Select the most significant positively observed change that is still visible. */
export declare function focusEvent(before: Snapshot | undefined, after: Snapshot, scene: Scene): string | undefined;
/** Camera offset which places a scene mark at the viewport center, matching paint(). */
export declare function targetCamera(scene: Scene, id: string, width: number, height: number, zoom: number): Camera | undefined;
/** Smoothly interpolate camera offsets and zoom with clamped smoothstep progress. */
export declare function easeCamera(from: Camera, to: Camera, t: number): Camera;
