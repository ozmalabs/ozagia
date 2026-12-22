/** A small rolling frame-time budget with hysteresis to avoid quality flapping. */
export class FrameBudget {
    capacity = 120;
    values = [];
    cursor = 0;
    fullStreak = 0;
    economyStreak = 0;
    quality = 'full';
    sample(elapsedMs) {
        if (!Number.isFinite(elapsedMs) || elapsedMs < 0)
            return;
        if (this.values.length < this.capacity)
            this.values.push(elapsedMs);
        else {
            this.values[this.cursor] = elapsedMs;
            this.cursor = (this.cursor + 1) % this.capacity;
        }
        if (this.values.length < 12)
            return;
        const { medianMs, p95Ms } = this.statistics();
        if (medianMs > 20 || p95Ms > 34) {
            this.economyStreak++;
            this.fullStreak = 0;
            if (this.economyStreak >= 3)
                this.quality = 'economy';
        }
        else if (medianMs < 14 && p95Ms < 24) {
            this.fullStreak++;
            this.economyStreak = 0;
            if (this.fullStreak >= 8)
                this.quality = 'full';
        }
        else {
            this.fullStreak = 0;
            this.economyStreak = 0;
        }
    }
    reset() {
        this.values.length = 0;
        this.cursor = 0;
        this.fullStreak = 0;
        this.economyStreak = 0;
        this.quality = 'full';
    }
    report() {
        const { medianMs, p95Ms } = this.statistics();
        return { quality: this.quality, medianMs, p95Ms, samples: this.values.length };
    }
    statistics() {
        if (!this.values.length)
            return { medianMs: 0, p95Ms: 0 };
        const sorted = [...this.values].sort((a, b) => a - b);
        const middle = sorted.length >> 1;
        const medianMs = sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
        return { medianMs, p95Ms: sorted[Math.ceil(sorted.length * .95) - 1] };
    }
}
