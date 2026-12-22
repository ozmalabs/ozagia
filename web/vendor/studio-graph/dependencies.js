import { layers } from './layout.js';
import { validate } from './model.js';
/** Keep the cycle-safe ranks of layers, then order neighbors by their average position. */
export function dependencies(graph, options) {
    const scene = layers(validate(graph), options);
    const columns = new Map();
    const neighbors = new Map();
    for (const m of scene.marks) {
        if (!columns.has(m.x))
            columns.set(m.x, []);
        columns.get(m.x).push(m);
        neighbors.set(m, []);
    }
    for (const { from, to } of scene.links) {
        neighbors.get(from).push(to);
        neighbors.get(to).push(from);
    }
    const ordered = [...columns.entries()].sort(([a], [b]) => a - b);
    function sweep(step) {
        for (let i = step === 1 ? 1 : ordered.length - 2; i >= 0 && i < ordered.length; i += step) {
            const column = ordered[i][1];
            if (column.length < 2)
                continue;
            const x = ordered[i - step][0];
            const score = new Map();
            for (const mark of column) {
                let total = 0, count = 0;
                for (const other of neighbors.get(mark))
                    if (other.x === x) {
                        total += other.y;
                        count++;
                    }
                score.set(mark, count ? total / count : mark.y);
            }
            column.sort((a, b) => score.get(a) - score.get(b));
            column.forEach((m, row) => { m.y = (row + .5) * scene.height / column.length; });
        }
    }
    for (let i = 0; i < 4; i++) {
        sweep(1);
        sweep(-1);
    }
    return scene;
}
