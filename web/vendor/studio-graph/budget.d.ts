/** A small rolling frame-time budget with hysteresis to avoid quality flapping. */
export declare class FrameBudget {
    private readonly capacity;
    private readonly values;
    private cursor;
    private fullStreak;
    private economyStreak;
    private quality;
    sample(elapsedMs: number): void;
    reset(): void;
    report(): {
        quality: 'full' | 'economy';
        medianMs: number;
        p95Ms: number;
        samples: number;
    };
    private statistics;
}
