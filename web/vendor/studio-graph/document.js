import { admit } from './aperture.js';
import { decodeRecording, encodeRecording } from './recording.js';
import { GraphStream } from './stream.js';
export const MAX_DOCUMENT_BYTES = 10 * 1024 * 1024;
export const MAX_DOCUMENT_FRAMES = 10_000;
/** Read an offline graph snapshot, v1 recording, or newline-delimited stream capture. */
export function readDocument(text) {
    if (typeof text !== 'string' || new TextEncoder().encode(text).length > MAX_DOCUMENT_BYTES) {
        throw new Error('Document exceeds size limit');
    }
    let value;
    try {
        value = JSON.parse(text);
    }
    catch {
        // JSONL is considered only after JSON parsing fails; never evaluate input as JavaScript.
        return readJsonLines(text);
    }
    if (isRecording(value))
        return decodeRecording(text);
    if (value && typeof value === 'object' && Object.hasOwn(value, 'at'))
        return readJsonLines(text);
    const snapshot = admit(value);
    if (snapshot.aperture.stale)
        throw new Error('Stale snapshots cannot be recorded');
    return [{ at: 0, snapshot }];
}
function isRecording(value) {
    return !!value && typeof value === 'object' && !Array.isArray(value) &&
        value.schema === 'ozma.graph-recording/v1';
}
function difference(edges, other) {
    const counts = new Map();
    for (const edge of other) {
        const key = JSON.stringify(edge);
        counts.set(key, (counts.get(key) ?? 0) + 1);
    }
    return edges.filter(edge => {
        const key = JSON.stringify(edge), count = counts.get(key) ?? 0;
        if (!count)
            return true;
        counts.set(key, count - 1);
        return false;
    });
}
/** Encode a sampled sequence, without claiming events between samples. */
export function encodeCapture(input) {
    const frames = decodeRecording(encodeRecording(input));
    if (!frames.length)
        throw new Error('Empty capture');
    const text = frames.map(({ snapshot, at }, i) => {
        if (!i)
            return JSON.stringify({ at, snapshot });
        const previous = frames[i - 1].snapshot;
        if (snapshot.revision <= previous.revision || JSON.stringify(snapshot.aperture) !== JSON.stringify(previous.aperture)) {
            throw new Error('Capture requires increasing revisions and fixed aperture metadata');
        }
        const old = new Map(previous.graph.nodes.map(n => [n.id, JSON.stringify(n)]));
        const ids = new Set(snapshot.graph.nodes.map(n => n.id));
        const delta = {
            source: snapshot.source, apertureId: snapshot.aperture.id, scope: snapshot.aperture.scope,
            generation: snapshot.aperture.generation, baseRevision: previous.revision, revision: snapshot.revision,
            upsertNodes: snapshot.graph.nodes.filter(n => old.get(n.id) !== JSON.stringify(n)),
            removeNodeIds: [...old.keys()].filter(id => !ids.has(id)),
            addEdges: difference(snapshot.graph.edges, previous.graph.edges),
            removeEdges: difference(previous.graph.edges, snapshot.graph.edges),
        };
        return JSON.stringify({ at, delta });
    }).join('\n') + '\n';
    if (new TextEncoder().encode(text).length > MAX_DOCUMENT_BYTES ||
        frames.reduce((n, f) => n + f.snapshot.graph.nodes.length + f.snapshot.graph.edges.length, 0) > 500_000) {
        throw new Error('Capture exceeds workspace limits');
    }
    return text;
}
function readJsonLines(text) {
    const lines = text.split(/\r?\n/).filter(line => line.trim() !== '');
    if (lines.length < 1 || lines.length > MAX_DOCUMENT_FRAMES)
        throw new Error('Invalid capture frame count');
    const stream = new GraphStream();
    const frames = [];
    let expanded = 0;
    let identity, previousAt = -1;
    for (let i = 0; i < lines.length; i++) {
        let envelope;
        try {
            envelope = JSON.parse(lines[i]);
        }
        catch {
            throw new Error(`Invalid JSONL line ${i + 1}`);
        }
        if (!envelope || typeof envelope !== 'object' || Array.isArray(envelope))
            throw new Error('Invalid JSONL envelope');
        const item = envelope;
        if (!Number.isSafeInteger(item.at) || item.at < 0 || item.at < previousAt)
            throw new Error('Invalid capture timestamp');
        const hasSnapshot = Object.hasOwn(item, 'snapshot'), hasDelta = Object.hasOwn(item, 'delta');
        if (Object.keys(item).some(k => !['at', 'snapshot', 'delta'].includes(k)) || hasSnapshot === hasDelta)
            throw new Error('Invalid JSONL envelope');
        if (i === 0 && !hasSnapshot)
            throw new Error('Capture must begin with a full snapshot');
        if (i > 0 && hasSnapshot)
            throw new Error('Capture must contain one initial snapshot');
        let snapshot;
        if (hasSnapshot)
            snapshot = stream.accept(admit(item.snapshot));
        else
            snapshot = stream.patch(item.delta);
        if (snapshot.aperture.stale)
            throw new Error('Stale snapshots cannot be recorded');
        const current = JSON.stringify([snapshot.source, snapshot.aperture.id, snapshot.aperture.scope, snapshot.aperture.generation]);
        if (identity !== undefined && current !== identity)
            throw new Error('Mixed capture scopes');
        identity = current;
        previousAt = item.at;
        // A small delta stream can otherwise expand into thousands of large copies.
        expanded += snapshot.graph.nodes.length + snapshot.graph.edges.length;
        if (expanded > 500_000)
            throw new Error('Expanded capture exceeds graph element limit');
        frames.push({ at: previousAt, snapshot });
    }
    return frames;
}
