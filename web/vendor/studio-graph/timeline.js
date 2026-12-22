import { admit } from './aperture.js';
const MAX_PULSES = 256;
const MAX_DURATION_MS = 3000;
/** Screen-space, short-lived activity rings from positively observed graph changes. */
export class Timeline {
    previous;
    pulses = [];
    identity;
    observe(snapshot, nowMs) {
        let next;
        try {
            next = admit(snapshot);
        }
        catch (e) {
            this.clear();
            throw e;
        }
        if (next.aperture.stale) {
            this.clear();
            return;
        }
        const identity = { source: next.source, id: next.aperture.id, scope: next.aperture.scope, generation: next.aperture.generation };
        const same = this.identity && this.identity.source === identity.source && this.identity.id === identity.id &&
            this.identity.scope === identity.scope && this.identity.generation === identity.generation;
        if (!same)
            this.pulses = [];
        const before = this.previous;
        if (same && before && next.revision <= before.revision) {
            this.clear();
            return;
        }
        this.identity = identity;
        this.previous = next;
        if (next.aperture.stale || !same || !before || before.aperture.stale || next.revision <= before.revision)
            return;
        const old = new Map(before.graph.nodes.map(node => [node.id, node]));
        const visible = new Set(next.graph.nodes.map(n => n.id));
        this.pulses = this.pulses.filter(p => visible.has(p.node));
        for (const node of next.graph.nodes) {
            const prior = old.get(node.id);
            const runningIncrease = !!prior && !!node.metrics && !!prior.metrics && node.metrics.running > prior.metrics.running;
            const newSequence = node.seq !== undefined && (!prior || node.seq > (prior.seq ?? -1));
            if (runningIncrease || newSequence)
                this.pulses.push({ node: node.id, started: nowMs });
        }
        if (this.pulses.length > MAX_PULSES)
            this.pulses.splice(0, this.pulses.length - MAX_PULSES);
    }
    clear() {
        this.previous = undefined;
        this.identity = undefined;
        this.pulses = [];
    }
    active(nowMs) {
        this.pulses = this.pulses.filter(pulse => nowMs >= pulse.started && nowMs - pulse.started < MAX_DURATION_MS);
        return this.pulses.length > 0;
    }
    paint(canvas, marks, nowMs, durationMs, color) {
        this.active(nowMs);
        const ctx = canvas.getContext('2d');
        if (!ctx)
            return;
        const byId = new Map(marks.map(mark => [mark.node.id, mark]));
        const duration = Number.isFinite(durationMs) ? Math.max(1, Math.min(MAX_DURATION_MS, durationMs)) : MAX_DURATION_MS;
        ctx.save();
        for (const pulse of this.pulses) {
            const mark = byId.get(pulse.node);
            if (!mark)
                continue;
            const progress = Math.max(0, Math.min(1, (nowMs - pulse.started) / duration));
            if (progress >= 1)
                continue;
            ctx.beginPath();
            ctx.arc(mark.x, mark.y, Math.max(0, mark.r) + progress * Math.max(12, mark.r * 1.8), 0, Math.PI * 2);
            ctx.strokeStyle = color;
            ctx.globalAlpha = 1 - progress;
            ctx.lineWidth = 1.5;
            ctx.stroke();
        }
        ctx.restore();
    }
}
