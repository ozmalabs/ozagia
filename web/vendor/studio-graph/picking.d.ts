import type { Mark } from './model.js';
/** Index the last painted screen coordinates; ties follow painter order. */
export declare function pickIndex(marks: readonly Mark[], tiles?: boolean): (x: number, y: number) => Mark | undefined;
