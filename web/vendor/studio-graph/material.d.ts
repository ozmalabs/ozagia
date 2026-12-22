import type { Scene } from './model.js';
export type MaterialRule = {
    kind?: string;
    state?: string;
    color: string;
    scale: number;
};
export declare function parseMaterials(value: unknown): MaterialRule[];
export declare function applyMaterials(scene: Scene, rules: readonly MaterialRule[]): {
    scene: Scene;
    colors: Map<string, string>;
};
