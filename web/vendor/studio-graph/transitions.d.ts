import { type Snapshot } from './aperture.js';
export type Transition = {
    id: string;
    kind: 'appeared' | 'state' | 'activity' | 'linked';
    from?: string;
    to?: string;
};
/** Report only positively observed changes within one fresh, monotonic aperture stream. */
export declare function transitions(before: Snapshot | undefined, after: Snapshot): Transition[];
