import { cpSync, rmSync } from 'node:fs';
const dest = new URL('../dist/graph-programs/', import.meta.url);
rmSync(dest, { recursive: true, force: true });
cpSync(new URL('../vendor/studio-graph/', import.meta.url), dest, { recursive: true });
