import { type Snapshot } from './aperture.js';
/** Apply a workload envelope only to the exact independently admitted observation. */
export declare function bindWorkload(input: Snapshot, value: unknown, capabilities: ReadonlySet<string>): Snapshot;
