/** Index the last painted screen coordinates; ties follow painter order. */
export function pickIndex(marks, tiles = false) {
    const buckets = new Map();
    const cell = (n) => Math.floor(n / 32);
    for (const mark of marks) {
        const key = `${cell(mark.x)},${cell(mark.y)}`;
        const group = buckets.get(key);
        if (group)
            group.push(mark);
        else
            buckets.set(key, [mark]);
    }
    const order = new Map(marks.map((m, i) => [m, i]));
    return (x, y) => {
        if (!Number.isFinite(x) || !Number.isFinite(y))
            return;
        let top = -1;
        // The canvas painter clamps radii to at most 22 CSS pixels.
        for (let dx = -1; dx <= 1; dx++)
            for (let dy = -1; dy <= 1; dy++) {
                const group = buckets.get(`${cell(x) + dx},${cell(y) + dy}`);
                if (!group)
                    continue;
                for (const mark of group) {
                    const a = Math.abs(x - mark.x), b = Math.abs(y - mark.y);
                    if ((tiles ? Math.max(a, b) : Math.hypot(a, b)) <= Math.max(9, mark.r))
                        top = Math.max(top, order.get(mark));
                }
            }
        return marks[top];
    };
}
