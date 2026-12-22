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
    private usage;
    accept(input: Snapshot): void;
    series(id: string): Sample[];
    resources(id: string): {
        thread_cpu_ns: number | null;
        process_peak_rss_bytes: number | null;
        gpu_memory_bytes: number | null;
        input_tokens: number | null;
        output_tokens: number | null;
        revision: number;
    }[];
    clear(): void;
    private sameStream;
}
export {};
