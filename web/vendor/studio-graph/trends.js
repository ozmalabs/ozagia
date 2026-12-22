import { admit } from './aperture.js';
/** Keeps bounded metric observations for currently visible, measured workers. */
export class Trends {
    stream;
    revision;
    values = new Map();
    accept(input) {
        let snapshot;
        try {
            snapshot = admit(input);
        }
        catch (error) {
            this.clear();
            throw error;
        }
        if (snapshot.aperture.stale) {
            this.clear();
            return;
        }
        const stream = { source: snapshot.source, id: snapshot.aperture.id, scope: snapshot.aperture.scope, generation: snapshot.aperture.generation };
        if (this.stream && !this.sameStream(this.stream, stream))
            this.clear();
        if (this.revision !== undefined && snapshot.revision <= this.revision) {
            if (snapshot.revision < this.revision)
                this.clear();
            return;
        }
        const current = new Map(snapshot.graph.nodes.filter(n => n.kind === 'worker' && n.metrics).map(n => [n.id, n.metrics]));
        for (const id of this.values.keys())
            if (!current.has(id))
                this.values.delete(id);
        for (const [id, metrics] of current) {
            const samples = this.values.get(id) ?? [];
            samples.push({ revision: snapshot.revision, running: metrics.running, queued: metrics.queued, attempts: metrics.attempts });
            if (samples.length > 60)
                samples.shift();
            this.values.set(id, samples);
        }
        this.stream = stream;
        this.revision = snapshot.revision;
    }
    series(id) { return (this.values.get(id) ?? []).map(sample => ({ ...sample })); }
    clear() { this.stream = undefined; this.revision = undefined; this.values.clear(); }
    sameStream(a, b) {
        return a.source === b.source && a.id === b.id && a.scope === b.scope && a.generation === b.generation;
    }
}
