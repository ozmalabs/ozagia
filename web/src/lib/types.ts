/** Shapes of the console API responses the site reads. Only used fields are listed. */

export type JournalState = 'present' | 'absent' | 'unavailable';

export interface SiteProject {
  id: string;
  name: string;
  journal: JournalState;
  role: 'viewer' | 'contributor' | 'approver' | 'owner' | null;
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

export interface AttentionMember {
  occurrence: string;
  label: string;
  since: number;
  presented: { presentation: string; at: number; surface: string; replay_of: string | null }[];
  snoozed_until: number | null;
}

export interface AttentionItem {
  id: string;
  /** 'aware' is an automatic approval by the gate policy: quiet, never urgent, never a notification. */
  kind: 'decision' | 'blocker' | 'failed' | 'stale' | 'aware' | string;
  rank: number;
  urgent: boolean;
  project_id: string;
  project_name: string;
  intent_id: string;
  title: string;
  since: number;
  members: AttentionMember[];
}

export interface AttentionSource {
  project_id: string;
  name: string;
  state: 'current' | 'absent' | 'unavailable';
  affects_answer: boolean;
  detail?: string;
}

export interface AttentionPayload {
  schema: 'ozagia.attention.v1';
  generated_at: number;
  items: AttentionItem[];
  snoozed: AttentionItem[];
  count: number;
  running: { project_id: string; intent_id: string; work_id: string; attempt_id: string; title: string; worker_ref: string | null; started_at: number | null }[];
  sources: AttentionSource[];
  unlinked_decisions: number;
  coverage: { derived: string[]; not_yet_derived: string[] };
  /** False when this console has no personal state (remote or read-only). */
  personal: boolean;
}

export interface GoalAttempt {
  attempt_id: string;
  state: 'queued' | 'running' | 'terminal' | string;
  outcome: string | null;
  worker_ref: string | null;
  assignment_ref: string | null;
  created_at: number;
  started_at: number | null;
  finished_at: number | null;
  detail: string | null;
  evidence_refs: string[];
}

export interface GoalWork {
  work_id: string;
  title: string;
  kind: string;
  state: string;
  revision: number;
  revision_hash: string;
  revision_current: boolean;
  description: string;
  milestone_id: string | null;
  depends_on: string[];
  blocked_by: string[];
  stale_reason: string | null;
  created_at: number;
  updated_at: number;
  attempts: GoalAttempt[];
}

export interface Gate {
  gate_id: string;
  status: string;
  revision_hash: string;
  revision_current?: boolean;
  target?: string | null;
  action_digest?: string | null;
  expected_base?: string | null;
  policy_version?: string | null;
  evidence_refs?: string[];
  expires_at?: number | null;
  record_id?: string;
  decision?: { status: string; record_id?: string } | null;
}

export interface TrackerReference {
  tracker: string;
  item: string;
  revision: string | null;
  status: string;
  title: string | null;
  item_state: string | null;
  url: string | null;
  post_history: { record_id: string; source: string; result: string | null; permalink: string; timestamp: number }[];
  post_history_count: number;
}

export interface GoalPayload {
  schema: 'ozagia.console.goal.v1';
  project_id: string;
  project_name: string;
  intent_id: string;
  status: string;
  intent: { revision: number; revision_hash: string; requested_outcome: string; criteria: string[]; updated_at: number; created_at: number; state: string };
  revision: { revision: number; revision_hash: string; requested_outcome: string; criteria: string[]; record_id: string; reason: string };
  criteria: { criterion: string; status: string; in_current_revision: boolean }[];
  criteria_summary: { total: number; satisfied: number; pending: number };
  evidence: { verified: { record_id?: string; source?: string; refs?: string[]; evidence_id?: string | null }[]; pending: { record_id?: string; source?: string; refs?: string[]; evidence_id?: string | null }[] };
  work_summary: { by_state: Record<string, number>; queued_ready: number; queued_blocked: number };
  pending_decision: (Gate & { record_id: string }) | null;
  blocker: { kind: string; summary: string; gate_id?: string; next_operation?: string } | null;
  operations: { id: string; label: string; enabled: boolean; reason?: string | null }[];
  gates: Gate[];
  decisions: {
    decision?: string;
    status?: string;
    gate_id: string;
    record_id: string;
    revision_hash: string;
    detail?: string;
    actor?: string;
  }[];
  last_event: { seq: number; record_id: string; event: string; timestamp: number } | null;
  cursor: number;
  linked: boolean;
  project_link_ids: string[];
  work: GoalWork[];
  work_total: number;
  work_truncated: boolean;
  tracker_references: TrackerReference[];
  writes: boolean;
  role: 'viewer' | 'contributor' | 'approver' | 'owner' | null;
}

export interface JournalEvent {
  seq: number;
  record_id: string;
  event: string;
  intent_id: string;
  actor: string;
  timestamp: number;
  payload: Record<string, unknown>;
}

export interface ReturnToWork {
  milestones: { seq: number; record_id: string; event: string; timestamp: number; summary: string }[];
  blocked_steps: { seq: number; record_id: string; event: string; timestamp: number; summary: string; state?: string }[];
  decisions: { seq: number; record_id: string; event: string; timestamp: number; summary: string }[];
  approval_requests: { seq: number; record_id: string; event: string; timestamp: number; summary: string }[];
  cursor: number;
  next_cursor: number;
  more: boolean;
}

/** Gate assurance levels, weakest first (ozagia.core.gate_policy.LEVELS). */
export type AssuranceLevel = 'automatic' | 'confirm' | 'reauthenticate' | 'physical' | 'terminal';

/** A security key on the account page. The key itself never reaches the site. */
export interface SecurityKey {
  credential_id: string;
  label: string;
  alg: string;
  created_at: number;
  last_used_at: number | null;
  transports: string[];
}

/** The account's security keys, and whether this console can use them for Physical approval. */
export interface SecurityKeysView {
  schema: string;
  credentials: SecurityKey[];
  max_credentials: number;
  physical: { available: boolean; reason: string | null };
}

/** What a decision or evidence write is bound to, from the console's preview. */
export interface AssurancePreview {
  level: AssuranceLevel;
  available: boolean;
  reason: string | null;
  reauth_ready: boolean;
  assurance_policy_version: string;
  binding: Record<string, unknown>;
  binding_digest: string;
  gate_status?: string;
}

export interface GatePolicyView {
  schema: 'ozagia.console.gate_policy.v1';
  project_id: string;
  project_name: string;
  policy_version: string;
  policy: { decision: AssuranceLevel; evidence: AssuranceLevel; gates: Record<string, AssuranceLevel> };
  at: number | null;
  levels: AssuranceLevel[];
  editable: boolean;
}

export interface GatePolicyPreview {
  project_id: string;
  policy_version: string;
  expected_policy_version: string;
  current_policy: GatePolicyView['policy'];
  proposed_policy: GatePolicyView['policy'];
  required_level: AssuranceLevel;
  available: boolean;
  reason: string | null;
  reauth_ready: boolean;
  binding_digest: string;
}
