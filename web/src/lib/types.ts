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
  depends_on?: string[];
  attempts_truncated?: boolean;
  attempts?: { attempt_id: string; state: string; outcome?: string | null; worker_ref?: string | null; last_seq?: number; revision_current?: boolean }[];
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
  current_revision_work_omitted?: number;
  work_summary?: { by_state: Record<string, number>; queued_ready: number; queued_blocked: number };
  criteria_summary?: { total: number; satisfied: number; pending: number };
  pending_decision?: unknown;
  blocker?: unknown;
  last_event?: { seq: number; record_id: string; event: string; timestamp: number } | null;
  cursor?: number;
  project_links?: { project_id: string; link_id: string; primary: boolean; record_id: string; seq: number }[];
}

export interface ProjectDetail {
  stale_snapshot?: boolean;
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
  /**
   * 'aware' is an automatic approval by the gate policy. 'run' is a run of yours that failed or was
   * interrupted (action). 'run_update' is a run that finished or that someone else continued (aware).
   * 'run_request_outcome' is your run request that was approved or rejected (aware). Aware items are
   * quiet: rank 6, never urgent, never a notification.
   */
  kind: 'decision' | 'blocker' | 'failed' | 'stale' | 'aware' | 'run_request' | 'run' | 'run_update'
    | 'run_request_outcome' | string;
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
  post_history: { record_id: string; source: string; result: string | null; permalink: string; timestamp: number;
    draft?: string; comment_id?: string | null }[];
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
  instruction: InstructionPanel;
  work: GoalWork[];
  work_total: number;
  work_truncated: boolean;
  tracker_references: TrackerReference[];
  writes: boolean;
  /** This console accepts writes from a signed-in session. `writes` also needs the contributor role. */
  console_writes: boolean;
  role: 'viewer' | 'contributor' | 'approver' | 'owner' | null;
  investigations: GoalInvestigation[];
}

/** An investigation linked to this goal. `available: false` means the file cannot be read now. */
export interface GoalInvestigation {
  investigation_id: string;
  project_id: string;
  linked_at: number;
  linked_by: string;
  link_record_id: string;
  available: boolean;
  reason: string | null;
  question: string | null;
  mode: string | null;
  counts: InvestigationCounts | null;
}

export interface InvestigationCounts {
  references: number;
  sources: number;
  claims: number;
  evidence: number;
  contradictions: number;
  open_contradictions: number;
  contradicted_claims: number;
}

export interface InvestigationLinkedGoal {
  intent_id: string;
  title: string;
}

export interface InvestigationSummary {
  project_id: string;
  investigation_id: string;
  question: string | null;
  mode: string | null;
  created_at: string | null;
  last_event_at: string | null;
  file_modified_ms: number;
  bytes: number;
  counts: InvestigationCounts;
  linked_goals: InvestigationLinkedGoal[];
}

export interface InvestigationProjectListing {
  project_id: string;
  project_name: string;
  role: 'viewer' | 'contributor' | 'approver' | 'owner' | null;
  can_link: boolean;
  links: 'current' | 'absent' | 'unavailable';
  investigations: InvestigationSummary[];
  truncated: boolean;
  limit: number;
  skipped: { investigation_id: string; reason: string }[];
  skipped_count: number;
}

/** One investigation's header: its summary and goal links (no project listing). */
export interface InvestigationItemResponse {
  schema: 'ozagia.console.research_investigation.v1';
  read_only: true;
  project_id: string;
  project_name: string;
  role: InvestigationProjectListing['role'];
  investigation: InvestigationSummary;
}

export interface InvestigationListing {
  schema: 'ozagia.console.research_investigations.v1';
  read_only: true;
  projects: InvestigationProjectListing[];
  projects_truncated: boolean;
  projects_limit: number;
}

export interface ResearchColumn {
  key: string;
  label: string;
}

export interface ResearchNodeRef {
  id: string;
  type: string;
  label: string;
}

/** One research view: the shared envelope from ozagia.core.research_ui. */
export interface ResearchView {
  schema: number;
  schema_name: string;
  view: string;
  title: string;
  investigation_id: string;
  project_id: string;
  project_name: string;
  columns: ResearchColumn[];
  nodes: ResearchNodeRef[];
  rows: Record<string, unknown>[];
  summary: Record<string, unknown> & { row_count?: number };
  provenance: Record<string, unknown>;
  omitted: { rows: number; reason: string; limit: number; graph?: unknown };
  not_assessed: string[];
  truth_assessed: false;
  note: string;
}

export interface ResearchNodeNeighbour {
  edge_id: string;
  edge_type: string;
  direction: 'in' | 'out';
  node: ResearchNodeRef;
}

/** One node for the inspector, with its typed neighbours. */
export interface ResearchNodeDetail {
  schema: number;
  schema_name: 'ozagia.research_ui.node';
  investigation_id: string;
  project_id: string;
  node: { id: string; type: string; label: string; fields: Record<string, unknown>; truncated: boolean };
  neighbours: ResearchNodeNeighbour[];
  neighbour_count: number;
  omitted: { neighbours: number; reason: string; limit: number };
  provenance: Record<string, unknown>;
  not_assessed: string[];
  truth_assessed: false;
  note: string;
  read_only: true;
}

/** One recorded instruction map state at the goal's current revision. */
export interface InstructionSlot {
  digest: string;
  mode: 'proposal' | 'confirmed';
  by: string;
  at: number;
  record_id: string;
  seq: number;
}

/** A dispatch check finding on a map: `block` stops confirmation and runs, `warn` is shown only. */
export interface InstructionFinding {
  code: string;
  severity: 'block' | 'warn';
  /** Node ids, or scope entries for a scope finding. */
  nodes: string[];
  message: string;
}

/** The confirmed map of an earlier revision, offered for this revision (see the goal's `carry`). */
export interface InstructionCarry {
  digest: string;
  source_revision: number;
  source_revision_hash: string;
  /** True once the offer is a pending proposal in the journal; false while it is only offered. */
  recorded: boolean;
  /** What the goal revision changed since the source revision, for the person who confirms. */
  changes: string[];
}

/** A goal's instruction map: the one shown (a pending proposal, else the confirmed map, else a carry) and its status. */
export interface InstructionPanel {
  revision_hash: string;
  /** The map runs and gate decisions bind to, or null when the goal has no confirmed map. */
  effective_digest: string | null;
  effective: InstructionSlot | null;
  pending: InstructionSlot | null;
  carry: InstructionCarry | null;
  shown: {
    digest: string;
    /** `carried` is a map from an earlier revision that is not recorded for this one yet. */
    status: 'proposal' | 'confirmed' | 'carried';
    /** Who confirmed or proposed the map; null for a carry that is not recorded yet. */
    by: string | null;
    at: number | null;
    /** The map as people read it, or null when it cannot be shown (see `error`). */
    prose: string | null;
    error: string | null;
    /** Acceptance criteria with no check; a proposal with any of these cannot be confirmed. */
    incomplete_acceptance: string[];
    findings: InstructionFinding[];
  } | null;
  can_confirm: boolean;
}

/** What a run would send for a goal's map, from the run preview (see `RunPreview.instruction`). */
export interface RunInstructionFacts {
  state: 'confirmed' | 'carried' | 'omitted' | 'none';
  digest: string | null;
  rendered_length: number;
  combined_length: number;
  limit: number;
  fits: boolean;
}

/** A refused preview can carry the goal's blocking findings instead of the facts. */
export type RunPreviewInstruction =
  | RunInstructionFacts
  | { findings: { code: string | null; nodes: string[] | null; message: string | null }[] };

export interface InstructionConfirmResult {
  schema: 'ozagia.console.instruction_result.v1';
  intent_id: string;
  revision_hash: string;
  digest: string;
  mode: 'proposal' | 'confirmed' | null;
  changed: boolean;
  duplicate: boolean;
  record_id: string | null;
  actor: string | null;
}

export interface ResearchLinkResult {
  schema: 'ozagia.console.research_link_result.v1';
  project_id: string;
  intent_id: string;
  investigation_id: string;
  linked: boolean;
  changed: boolean;
  duplicate: boolean;
  record_id: string | null;
  /** A concurrent change to this goal's links was recorded too; `linked` is the state now. */
  superseded_by_concurrent: boolean;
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
  /** What a gate decision says about the goal's map: confirmed (bound), carried (not in effect) or none. */
  instruction?: { state: 'confirmed' | 'carried' | 'none'; digest: string | null; carried_digest: string | null } | null;
}

/** Who may start runs from the site: the run part of the gate policy (absent in a journal = these defaults). */
export type RunStart = 'owner' | 'approver' | 'contributor';
export type RunApproval = 'none' | 'approver';
/** The levels a run may need. Automatic and terminal are not offered for runs. */
export type RunLevel = 'confirm' | 'reauthenticate' | 'physical';

export interface RunPolicyFields {
  start: RunStart;
  approval: RunApproval;
  level: RunLevel;
  quota_required: boolean;
}

export const DEFAULT_RUN_POLICY: RunPolicyFields = {
  start: 'owner',
  approval: 'none',
  level: 'confirm',
  quota_required: false,
};

export interface GatePolicyView {
  schema: 'ozagia.console.gate_policy.v1';
  project_id: string;
  project_name: string;
  policy_version: string;
  policy: {
    decision: AssuranceLevel;
    evidence: AssuranceLevel;
    gates: Record<string, AssuranceLevel>;
    /** Omitted by the server when every run field has its default. */
    runs?: RunPolicyFields;
  };
  at: number | null;
  levels: AssuranceLevel[];
  editable: boolean;
  /** People with a role on the project; owners only, otherwise null. */
  people?: number | null;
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

// The Run lens. Shapes match src/ozagia/core/agent_bridge.py; the browser never
// receives a raw agent-service record.
export type RunState = 'running' | 'finished' | 'failed' | 'interrupted' | 'unknown';

export interface RunControls {
  continue: boolean;
  cancel: boolean;
}

export interface RunRow {
  session: string;
  state: RunState;
  title: string;
  owner_session: boolean;
  /** False for a run older than the run history: its owner was not recorded. */
  owner_known: boolean;
  started_by: string | null;
  mine: boolean;
  busy: boolean;
  updated_at: number;
  controls: RunControls;
}

export interface RunPolicySummary extends RunPolicyFields {
  version: string | null;
  can_start: boolean;
  /** True when this person's sends wait for an approver: approval is approver and they are below approver. */
  sends_for_approval: boolean;
  local: boolean;
  summary: string;
}

export type InferenceRole = 'planner' | 'reviewer' | 'worker';

export interface InferenceSelection {
  role_models?: Partial<Record<InferenceRole, string>>;
  model_override: string | null;
  profile_id?: string | null;
  profile_revision?: string;
}

export interface RunsOverview {
  schema: 'ozagia.console.runs.v1';
  available: boolean;
  reason: string | null;
  message: string | null;
  project?: { id: string; name: string };
  role: string | null;
  policy?: RunPolicySummary;
  can_start?: boolean;
  can_approve?: boolean;
  can_control_others?: boolean;
  service?: { release: string; draining: boolean; busy: boolean; active_session: string | null; inference?: InferenceSelection | null };
  limits?: { request_max: number; timeout_default_s: number; timeout_max_s: number; submits_per_hour: number };
  runs: RunRow[];
  runs_truncated: boolean;
}

export interface RunAgent {
  id: string;
  title: string;
  status: string;
  detail: string;
  role: string;
  calls: number;
  edits: number;
  changes: string[];
}

export interface RunPlan {
  goal: string;
  kind: string;
  boundary: string;
  workers: { title: string; task: string }[];
  follow_up: { title: string; task: string } | null;
}

export interface RunMessage {
  role: string;
  text: string;
}

export interface RunTurn {
  inference?: InferenceSelection | null;
  at: number;
  by: string;
  mine: boolean;
  length: number;
  sha256: string;
  /** The approver who let this request start the run, when one did. */
  approved_by: string | null;
}

export interface RunView {
  schema: 'ozagia.console.run.v1';
  session: string;
  state: RunState;
  busy: boolean;
  project: { id: string; name: string };
  started_by: { label: string; mine: boolean } | null;
  owner_session: boolean;
  owner_known: boolean;
  turns: RunTurn[];
  inference?: InferenceSelection | null;
  controls: RunControls;
  goal: { intent_id: string; state: string; label: string } | null;
  status: {
    coordinator: 'Idle' | 'Working' | 'Waiting';
    phase: string;
    active_agent: RunAgent | null;
    active_workers: number;
    totals: { calls: number; edits: number };
  };
  plan: RunPlan | null;
  project_status: string | null;
  messages: RunMessage[];
  agents: RunAgent[];
}

export interface RunSubmitted {
  schema: 'ozagia.console.run_submit.v1';
  session: string;
  state: 'running';
  replayed: boolean;
  timeout_seconds: number;
  /** Present when this console could not record who started the run. */
  recorded?: boolean;
  message?: string;
}

/** What the site shows before a start is sent, with the digest the sender echoes back. */
export interface RunPreview {
  schema: 'ozagia.console.run_preview.v1';
  inference?: InferenceSelection | null;
  available: boolean;
  reason: string | null;
  message: string | null;
  level: RunLevel | null;
  binding_digest: string | null;
  policy_version: string | null;
  approval: RunApproval | null;
  /** starter: this person sends it at the level; approver: it waits for an approver; nobody: local console. */
  requires: 'starter' | 'approver' | 'nobody' | null;
  reauth_ready?: boolean;
  /** The goal's map facts when the request names a goal (`intent_id`); null or absent otherwise. */
  instruction?: RunPreviewInstruction | null;
}

export type RunRequestStatus =
  | 'pending'
  | 'approving'
  | 'approved'
  | 'rejected'
  | 'expired'
  | 'cancelled'
  | 'revoked'
  | 'unconfirmed';

/** What a follow-up or a new run becomes: where the run goes, once the request is decided. */
export interface RunRequestTarget {
  kind: 'new' | 'continue';
  run: string | null;
  owner_session: boolean | null;
  started_by: string | null;
}

export interface RunRequestView {
  inference?: InferenceSelection | null;
  id: string;
  status: RunRequestStatus;
  project_id: string;
  requester: { label: string; mine: boolean; short_id: string };
  text: string;
  text_sha256: string;
  /** True when the text holds control or bidirectional characters, which a request may not store. */
  hidden_characters: boolean;
  timeout_seconds: number;
  session: string;
  target: RunRequestTarget;
  created_at: number;
  expires_at: number;
  decided_at: number | null;
  decided_by: string | null;
  run_session: string | null;
  policy_version: string;
  can_decide: boolean;
  can_cancel: boolean;
  /** Set for pending requests an approver may decide. */
  level?: RunLevel;
  /** The digest for each decision, at the current policy. The decision sends the one it chose. */
  digests?: { approve: string; reject: string };
  /** False when the request was made under an earlier policy; approving uses the current one. */
  policy_current?: boolean;
}

/** The reply to a start or follow-up that an approver must decide first. */
export interface RunRequestCreated {
  schema: 'ozagia.console.run_request_created.v1';
  replayed: boolean;
  request: RunRequestView;
}

export interface RunRequests {
  schema: 'ozagia.console.run_requests.v1';
  project: { id: string; name: string };
  can_approve: boolean;
  requests: RunRequestView[];
  truncated: boolean;
}
