import type { Scene } from './model.js';
import type { Experience } from './experience.js';
/** Render a portable, self-contained dark SVG scene. */
export declare function renderSvg(scene: Scene, experience: Experience, overrides?: ReadonlyMap<string, string>): string;
