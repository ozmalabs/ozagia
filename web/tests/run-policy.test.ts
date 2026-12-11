import { describe, expect, it } from 'vitest';
import { endCopy, ownerText, requestTone, REQUEST_STATUS_LABELS } from '../src/lib/run-copy';
import {
  PRESET_LABELS,
  RUN_PRESETS,
  fieldsSentence,
  presetFor,
  type RunPresetName,
} from '../src/lib/run-policy';
import { DEFAULT_RUN_POLICY, type RunPolicyFields } from '../src/lib/types';

describe('run policy presets', () => {
  it('the single-user preset is the default, so a project with no runs record needs no setup', () => {
    expect(RUN_PRESETS['single-user']).toEqual(DEFAULT_RUN_POLICY);
    expect(presetFor(DEFAULT_RUN_POLICY)).toBe('single-user');
  });

  it('team and open differ only where their intent differs', () => {
    expect(RUN_PRESETS.team).toEqual({ start: 'contributor', approval: 'approver', level: 'confirm', quota_required: false });
    expect(RUN_PRESETS.open).toEqual({ start: 'contributor', approval: 'none', level: 'confirm', quota_required: false });
  });

  it('a combination no preset covers is custom, not a preset', () => {
    const custom: RunPolicyFields = { start: 'contributor', approval: 'none', level: 'physical', quota_required: true };
    expect(presetFor(custom)).toBeNull();
    expect(fieldsSentence(custom)).toBe(
      'Contributors and above may start runs; the person who starts a run confirms it at the Physical level. A quota window must be active.',
    );
  });

  it('every preset has a label, and the sentence names the start and the level', () => {
    for (const name of Object.keys(RUN_PRESETS) as RunPresetName[]) {
      expect(PRESET_LABELS[name]).toBeTruthy();
      expect(fieldsSentence(RUN_PRESETS[name])).toMatch(/may start runs; .* level/);
    }
    expect(fieldsSentence(RUN_PRESETS.team)).toBe(
      'Contributors and above may start runs; people below approver send a request that an approver other than the requester decides at the Confirm level; approvers and owners start at that level.',
    );
  });
});

describe('run copy', () => {
  it('says why a live view stopped, including the end states the page used to hide', () => {
    expect(endCopy('turn_finished', 'finished')).toBe('The turn has finished.');
    expect(endCopy('turn_finished', 'failed')).toBe('The turn failed.');
    expect(endCopy('turn_finished', 'interrupted')).toMatch(/interrupted/);
    expect(endCopy('access_ended')).toMatch(/access to this run ended/);
    expect(endCopy('not_found')).toMatch(/no longer in the agent service/);
    expect(endCopy('server_stopping')).toMatch(/restarting/);
    expect(endCopy('time_limit')).toMatch(/reconnecting/);
  });

  it('labels owner sessions without calling them terminal sessions, and marks evicted owners as unknown', () => {
    expect(ownerText({ owner_session: true, owner_known: true })).toBe('Owner session');
    expect(ownerText({ owner_session: true, owner_known: false })).toBe(
      'owner of this run unknown — older than the run history',
    );
    expect(ownerText({ owner_session: false })).toBe('');
  });

  it('gives each request status a label and a tone', () => {
    expect(REQUEST_STATUS_LABELS.pending).toBe('Waiting for an approver');
    expect(requestTone('pending')).toBe('act');
    expect(requestTone('approved')).toBe('ok');
    expect(requestTone('expired')).toBe('neutral');
  });
});
