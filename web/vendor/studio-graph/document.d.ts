import { type RecordingFrame } from './recording.js';
export declare const MAX_DOCUMENT_BYTES: number;
export declare const MAX_DOCUMENT_FRAMES = 10000;
/** Read an offline graph snapshot, v1 recording, or newline-delimited stream capture. */
export declare function readDocument(text: string): RecordingFrame[];
/** Encode a sampled sequence, without claiming events between samples. */
export declare function encodeCapture(input: readonly RecordingFrame[]): string;
