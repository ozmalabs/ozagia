import { transitions } from './transitions.js';
const frequencies = {
    appeared: 660,
    state: 440,
    activity: 880,
    linked: 550,
};
/** Map positively observed graph transitions to bounded, deterministic audio cues. */
export function cues(before, after) {
    return transitions(before, after).slice(0, 4).map(event => ({
        id: event.id,
        frequency: frequencies[event.kind],
        // FNV-1a gives each stable node identity a repeatable position in [-1, 1].
        pan: (() => {
            let hash = 2166136261;
            for (let i = 0; i < event.id.length; i++)
                hash = Math.imul(hash ^ event.id.charCodeAt(i), 16777619);
            return (hash >>> 0) / 0xffffffff * 2 - 1;
        })(),
        duration: 0.2,
        kind: event.kind,
    }));
}
