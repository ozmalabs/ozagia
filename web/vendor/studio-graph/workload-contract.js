import { admit } from './aperture.js';
/** Apply a workload envelope only to the exact independently admitted observation. */
export function bindWorkload(input, value, capabilities) {
    const snapshot = admit(input);
    const a = snapshot.aperture;
    const binding = { schema: 'ozma.graph-workload/v1', source: snapshot.source, apertureId: a.id,
        scope: a.scope, generation: a.generation, revision: snapshot.revision };
    const cap = 'workload-counts/v1';
    if (a.stale || !capabilities.has(cap) || !value || typeof value !== 'object' || Array.isArray(value))
        throw Error('Unavailable workload binding');
    const v = value;
    if (Object.keys(v).length !== 8 || Object.entries(binding).some(([k, x]) => v[k] !== x) ||
        !Array.isArray(v.required) || v.required.length !== 1 || v.required[0] !== cap ||
        !Array.isArray(v.records) || v.records.length > 4096)
        throw Error('Invalid workload envelope');
    const visible = new Map(snapshot.graph.nodes.map(n => [n.id, n]));
    for (const row of v.records) {
        if (!row || typeof row !== 'object' || Array.isArray(row) || Object.keys(row).length !== 4)
            throw Error('Invalid workload record');
        const { id, running, queued, attempts } = row;
        if (typeof id !== 'string' || !/^[A-Za-z][A-Za-z0-9_:-]{0,63}$/.test(id))
            throw Error('Invalid workload ID');
        const node = visible.get(id);
        if (!node)
            throw Error('Missing or duplicate workload target');
        if (node.metrics && (node.metrics.running !== running || node.metrics.queued !== queued || node.metrics.attempts !== attempts))
            throw Error('Conflicting workload counts');
        node.metrics = { running, queued, attempts };
        visible.delete(id);
    }
    return admit(snapshot);
}
