import { type Snapshot } from './aperture.js';
export declare const MAX_RECORDING_FRAMES = 10000;
export type RecordingFrame = {
    at: number;
    snapshot: Snapshot;
};
/** Serialize admitted history frames into a bounded, portable recording. */
export declare function encodeRecording(frames: readonly RecordingFrame[]): string;
/** Parse and validate a recording; admission detaches data and strips node detail. */
export declare function decodeRecording(text: string): RecordingFrame[];
