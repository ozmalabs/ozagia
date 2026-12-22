import { type Snapshot } from './aperture.js';
type Sample = {
    revision: number;
    running: number;
    queued: number;
    attempts: number;
};
/** Keeps bounded metric observations for currently visible, measured workers. */
export declare class Trends {
    private stream?;
    private revision?;
    private values;
    accept(input: Snapshot): void;
    series(id: string): Sample[];
    clear(): void;
    private sameStream;
}
export {};
