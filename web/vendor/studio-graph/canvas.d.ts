import type { Mark, Node, Scene } from './model.js';
export type Camera = {
    zoom: number;
    x: number;
    y: number;
};
export type Paint = {
    quality?: 'full' | 'balanced' | 'economy';
    particles?: ReadonlyMap<string, number>;
    /** Another rendering layer supplies the node fills. Keep labels, rings and links. */
    overlayOnly?: boolean;
    linksPainted?: boolean;
    color: (node: Node) => string;
    linkColor?: (kind: string, destination: Node) => string;
    style: 'stars' | 'tiles' | 'paths';
    camera: Camera;
    selected?: string;
    highlight?: Set<string>;
    changed?: Set<string>;
    pulse?: number;
    newLinks?: Set<string>;
};
/** Paint a single frame. The host owns time, input handling and the data source. */
export declare function paint(canvas: HTMLCanvasElement, scene: Scene, options: Paint): Mark[];
