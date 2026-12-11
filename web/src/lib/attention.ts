/**
 * Attention levels decide visual weight. A component takes a level from the
 * attention model and never chooses colours itself.
 */
export type AttentionLevel = 'act' | 'aware' | 'ambient';

/** The rank of quiet entries (the server's RANK_AWARE): never urgent, never a notification, not counted. */
export const AWARE_RANK = 6;

/** Tones describe a state. Each tone has a text label and a shape, never colour alone. */
export type Tone = 'neutral' | 'act' | 'ok' | 'danger' | 'running';

export const TONE_SHAPES: Record<Tone, string> = {
  neutral: 'dot',
  act: 'diamond',
  ok: 'check',
  danger: 'cross',
  running: 'ring',
};
