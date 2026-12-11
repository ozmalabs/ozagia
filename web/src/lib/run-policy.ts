/**
 * Who may start runs from the site: the three presets, what each field means,
 * and the one-sentence effect shown beside each choice. Presets only write the
 * fields (gate_policy.RUN_PRESETS on the server holds the same values); any combination
 * of fields is valid, so a preset that no longer matches shows as "custom".
 */
import { DEFAULT_RUN_POLICY, type RunApproval, type RunLevel, type RunPolicyFields, type RunStart } from './types';

export type RunPresetName = 'single-user' | 'team' | 'open';

export const RUN_PRESETS: Record<RunPresetName, RunPolicyFields> = {
  'single-user': { ...DEFAULT_RUN_POLICY },
  team: { start: 'contributor', approval: 'approver', level: 'confirm', quota_required: false },
  open: { start: 'contributor', approval: 'none', level: 'confirm', quota_required: false },
};

export const PRESET_LABELS: Record<RunPresetName, string> = {
  'single-user': 'One person',
  team: 'A team with approval',
  open: 'An open team',
};

/** What each preset does, in one sentence. */
export const PRESET_TEXT: Record<RunPresetName, string> = {
  'single-user': 'Only the owner starts runs from the site, and each run asks for one Confirm click.',
  team: 'Contributors send run requests for an approver to decide; approvers and owners start runs directly, with one Confirm click.',
  open: 'Any contributor starts a run from the site directly, with one Confirm click.',
};

export const START_LABELS: Record<RunStart, string> = {
  owner: 'Owners only',
  approver: 'Approvers and owners',
  contributor: 'Contributors and above',
};

export const START_TEXT: Record<RunStart, string> = {
  owner: 'Only people with the owner role can start or continue a run from the site.',
  approver: 'Approvers and owners can start or continue runs. Contributors and viewers cannot.',
  contributor: 'Contributors, approvers and owners can start or continue runs. Viewers cannot.',
};

export const APPROVAL_LABELS: Record<RunApproval, string> = {
  none: 'None: the starter sends the run',
  approver: 'An approver decides each run',
};

export const APPROVAL_TEXT: Record<RunApproval, string> = {
  none: 'A run starts as soon as the person who sends it meets the level below.',
  approver:
    'People below approver send a request. An approver other than the requester decides it at the level below; approvers and owners start runs directly at that level.',
};

/** Only these levels apply to runs; Automatic and Terminal are not offered. */
export const RUN_LEVEL_LABELS: Record<RunLevel, string> = {
  confirm: 'Confirm',
  reauthenticate: 'Re-authenticate',
  physical: 'Physical',
};

export const RUN_LEVEL_TEXT: Record<RunLevel, string> = {
  confirm: 'A click on the preview of the run is enough.',
  reauthenticate: 'The person signs in again for this run, once.',
  physical: 'The person taps their security key over this run.',
};

export const QUOTA_TEXT =
  'Refuse site runs unless a quota window is active. Off by default; the quota record must be readable.';

export function sameFields(a: RunPolicyFields, b: RunPolicyFields): boolean {
  return (
    a.start === b.start && a.approval === b.approval && a.level === b.level && a.quota_required === b.quota_required
  );
}

/** The preset whose fields these are, or null for a custom combination. */
export function presetFor(fields: RunPolicyFields): RunPresetName | null {
  const found = (Object.keys(RUN_PRESETS) as RunPresetName[]).find((name) => sameFields(RUN_PRESETS[name], fields));
  return found ?? null;
}

/** The effect of a combination in one sentence, for the editor's summary line. */
export function fieldsSentence(fields: RunPolicyFields): string {
  const level = RUN_LEVEL_LABELS[fields.level];
  const who =
    fields.approval === 'approver'
      ? `people below approver send a request that an approver other than the requester decides at the ${level} level; approvers and owners start at that level`
      : `the person who starts a run confirms it at the ${level} level`;
  const quota = fields.quota_required ? ' A quota window must be active.' : '';
  return `${START_LABELS[fields.start]} may start runs; ${who}.${quota}`;
}
