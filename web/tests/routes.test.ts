import { describe, expect, it } from 'vitest';
import { relativeTime, stateLabel, workSummary } from '../src/lib/format';
import { href, matchRoute, section } from '../src/lib/routes';

describe('routes', () => {
  it('matches every view with stable URLs', () => {
    expect(matchRoute('/')).toEqual({ name: 'home' });
    expect(matchRoute('/projects')).toEqual({ name: 'projects' });
    expect(matchRoute('/p/ozma-ai')).toEqual({ name: 'project', projectId: 'ozma-ai' });
    expect(matchRoute('/p/ozagia/g/console-intent-1')).toEqual({
      name: 'goal',
      projectId: 'ozagia',
      intentId: 'console-intent-1',
      lens: 'overview',
    });
    expect(matchRoute('/p/ozagia/g/console-intent-1/plan')).toMatchObject({ lens: 'plan' });
    expect(matchRoute('/p/ozagia/g/console-intent-1/history/')).toMatchObject({ lens: 'history' });
    expect(matchRoute('/p/ozagia/g/x/other')).toEqual({ name: 'not-found' });
    expect(matchRoute('/system/components/')).toEqual({ name: 'components' });
    expect(matchRoute('/account')).toEqual({ name: 'account' });
    expect(href.account()).toBe('/account');
    expect(matchRoute('/p/../etc')).toEqual({ name: 'not-found' });
    expect(matchRoute('/nowhere')).toEqual({ name: 'not-found' });
  });

  it('builds dot-free URLs that round-trip for every allowed ID character', () => {
    for (const intentId of ['intent:with:colons', 'a.b.c', 'path/like@ref~1', 'x{y}^z']) {
      const url = href.goal('proj.a:b', intentId);
      expect(url).not.toContain('.');
      expect(matchRoute(url)).toEqual({ name: 'goal', projectId: 'proj.a:b', intentId, lens: 'overview' });
      expect(matchRoute(href.goal('p', intentId, 'plan'))).toMatchObject({ intentId, lens: 'plan' });
    }
  });

  it('assigns goal pages to the Projects section', () => {
    expect(section(matchRoute('/p/x/g/y'))).toBe('projects');
    expect(section(matchRoute('/system/components'))).toBe('system');
    expect(section(matchRoute('/nowhere'))).toBeNull();
  });
});

describe('formatting', () => {
  it('labels canonical states in plain language, never colour alone', () => {
    expect(stateLabel('accepted')).toEqual({ label: 'Open', tone: 'neutral' });
    expect(stateLabel('failed').tone).toBe('danger');
    expect(stateLabel('something_new').label).toBe('Something_new');
  });

  it('summarises work in a stable order', () => {
    expect(workSummary({ completed: 2, queued: 1, running: 1 })).toBe('1 running · 1 queued · 2 done');
    expect(workSummary(undefined)).toBe('');
  });

  it('formats relative times', () => {
    const now = Date.UTC(2026, 11, 10, 12);
    expect(relativeTime(now - 30_000, now)).toBe('just now');
    expect(relativeTime(now - 3 * 3600_000, now)).toMatch(/3 hours ago/);
  });
});
