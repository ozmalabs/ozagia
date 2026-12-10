/** Shapes of the console API responses the site reads. Only used fields are listed. */

export type JournalState = 'present' | 'absent' | 'unavailable';

export interface SiteProject {
  id: string;
  name: string;
  journal: JournalState;
}

export interface SiteSummary {
  schema: 'ozagia.console.site_summary.v1';
  projects: SiteProject[];
  /** True when this console accepts reviewed writes (loopback with a token). */
  writes: boolean;
}

export interface WorkRow {
  work_id: string;
  title: string;
  state: string;
  dependencies_ready?: boolean;
  blocked_by?: string[];
}

export interface IntentRow {
  intent_id: string;
  state: string;
  revision: number;
  revision_hash: string;
  requested_outcome: string;
  created_at: number;
  updated_at: number;
  work?: WorkRow[];
  current_revision_work?: WorkRow[];
  work_summary?: { by_state: Record<string, number>; queued_ready: number; queued_blocked: number };
  criteria_summary?: { total: number; satisfied: number; pending: number };
  pending_decision?: unknown;
  blocker?: unknown;
  last_event?: { seq: number; record_id: string; event: string; timestamp: number } | null;
  cursor?: number;
  project_links?: { project_id: string; link_id: string; primary: boolean; record_id: string; seq: number }[];
}

export interface ProjectDetail {
  project: { project_id: string; name: string };
  source: { journal_state: string; cursor?: number; checked_at?: string; stale_snapshot?: boolean };
  linked_intents: IntentRow[];
  standalone_intents: IntentRow[];
  error?: string;
}

export interface ProjectsPayload {
  projects: ProjectDetail[];
  local_writes?: boolean;
}

export interface StatusPayload {
  [key: string]: unknown;
}
