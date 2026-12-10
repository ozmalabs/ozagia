/**
 * Shared site data. The summary is small and loads first so the shell can
 * paint at once; each project's journal projection loads only when a page
 * needs it and is kept while the page is open.
 */
import { describeError, getJson } from './api';
import type { ProjectDetail, ProjectsPayload, SiteSummary } from './types';

type Load<T> = { status: 'idle' | 'loading' } | { status: 'ready'; data: T; at: number } | { status: 'error'; message: string };

export const summary = $state<{ value: Load<SiteSummary> }>({ value: { status: 'idle' } });
export const projects = $state<Record<string, Load<ProjectDetail>>>({});

let summaryRequest: Promise<void> | null = null;

export function loadSummary(force = false): Promise<void> {
  if (summaryRequest && !force) return summaryRequest;
  if (summary.value.status !== 'ready') summary.value = { status: 'loading' };
  summaryRequest = getJson<SiteSummary>('/api/site/summary')
    .then((data) => {
      summary.value = { status: 'ready', data, at: Date.now() };
    })
    .catch((error) => {
      summary.value = { status: 'error', message: describeError(error) };
    });
  return summaryRequest;
}

const inFlight = new Map<string, Promise<void>>();

export function loadProject(projectId: string, force = false): Promise<void> {
  const existing = inFlight.get(projectId);
  if (existing && !force) return existing;
  const current = projects[projectId];
  if (!current || current.status !== 'ready') projects[projectId] = { status: 'loading' };
  const request = getJson<ProjectsPayload>('/api/projects', { project_id: projectId })
    .then((payload) => {
      const detail = payload.projects[0];
      projects[projectId] = { status: 'ready', data: detail, at: Date.now() };
    })
    .catch((error) => {
      projects[projectId] = { status: 'error', message: describeError(error) };
    })
    .finally(() => inFlight.delete(projectId));
  inFlight.set(projectId, request);
  return request;
}

export function readyProject(projectId: string): ProjectDetail | null {
  const entry = projects[projectId];
  return entry?.status === 'ready' ? entry.data : null;
}

/** Whether the composer and project-level writes are available at all. */
export function canWrite(): boolean {
  return summary.value.status === 'ready' && summary.value.data.writes && writableProjects().length > 0;
}

/** Projects where the caller may create goals (contributor or above). */
export function writableProjects() {
  if (summary.value.status !== 'ready' || !summary.value.data.writes) return [];
  return summary.value.data.projects.filter((p) => p.role && p.role !== 'viewer');
}
