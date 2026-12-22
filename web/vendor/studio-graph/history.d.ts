import { type Snapshot } from './aperture.js';
/** Bounded replay of admitted observations. Stream changes and unusable observations reset history. */
export declare class HistoryBuffer {
    private readonly capacity;
    private entries;
    constructor(capacity: number);
    push(input: Snapshot, at: number): void;
    frames(): {
        snapshot: Snapshot;
        at: number;
    }[];
    clear(): void;
}
