import type { ProjectsPayload, ProjectDetail } from './types';

export type GraphNode = {
  id: string;
  kind: 'project' | 'intent' | 'work' | 'worker' | 'attempt';
  label: string;
  state: string;
  detail: string;
  project: string;
  seq: number;
};

export type GraphEdge = { source: string; target: string; kind: 'contains' | 'depends' | 'assigned' | 'attempt' };
export type GraphData = { nodes: GraphNode[]; edges: GraphEdge[]; warnings: string[] };

const scoped = (project: string, kind: string, id: string) => `${kind}:${encodeURIComponent(project)}:${encodeURIComponent(id)}`;
const seqOf = (n: unknown): number => typeof n === 'number' && Number.isFinite(n) && n >= 0 ? n : 0;

export function buildGraph(payload: ProjectsPayload): GraphData {
  const nodes: GraphNode[] = [];
  const edges: GraphEdge[] = [];
  const warnings: string[] = [];
  const workers = new Map<string, { ref: string; project: string; states: string[]; count: number; seq: number }>();
  const warn = (message: string) => { if (!warnings.includes(message)) warnings.push(message); };
  for (const project of payload.projects ?? []) {
    const projectId = project.project.project_id;
    const projectNode = scoped(projectId, 'project', projectId);
    nodes.push({ id: projectNode, kind: 'project', label: project.project.name, state: project.source.journal_state, detail: project.error ?? '', project: projectId, seq: seqOf(project.source.cursor) });
    if (project.error || project.source.journal_state === 'unavailable') warn(`Project ${projectId}: source unavailable; graph may be incomplete.`);
    if (project.source.stale_snapshot) warn(`Project ${projectId}: snapshot is stale or inconsistent.`);
    if ((project as ProjectDetail & { stale_snapshot?: boolean }).stale_snapshot) warn(`Project ${projectId}: snapshot is stale or inconsistent.`);
    const intents = [...(project.linked_intents ?? []), ...(project.standalone_intents ?? [])];
    for (const intent of intents) {
      const intentNode = scoped(projectId, 'intent', intent.intent_id);
      nodes.push({ id: intentNode, kind: 'intent', label: intent.requested_outcome || intent.intent_id, state: intent.state, detail: '', project: projectId, seq: seqOf(intent.last_event?.seq) });
      edges.push({ source: projectNode, target: intentNode, kind: 'contains' });
      const workRows = intent.current_revision_work ?? intent.work ?? [];
      if (intent.current_revision_work_omitted) warn(`Intent ${intent.intent_id}: work rows omitted by API limit.`);
      const workIds = new Set(workRows.map((work) => work.work_id));
      for (const work of workRows) {
        const workNode = scoped(projectId, 'work', work.work_id);
        nodes.push({ id: workNode, kind: 'work', label: work.title || work.work_id, state: work.dependencies_ready === false && work.state==='queued' ? 'blocked' : work.state, detail: work.blocked_by?.length ? `Waiting on ${work.blocked_by.length} dependencies` : '', project: projectId, seq: 0 });
        edges.push({ source: intentNode, target: workNode, kind: 'contains' });
        for (const dependency of work.depends_on ?? work.blocked_by ?? []) {
          if (!workIds.has(dependency)) { warn(`Work ${work.work_id}: dependency ${dependency} is not present in this payload.`); continue; }
          edges.push({ source: scoped(projectId, 'work', dependency), target: workNode, kind: 'depends' });
        }
        if (work.attempts_truncated) warn(`Work ${work.work_id}: attempts omitted by API limit.`);
        const attempts = (work.attempts ?? []).filter((attempt) => attempt.revision_current !== false);
        for (const attempt of attempts) {
          const attemptNode = scoped(projectId, 'attempt', attempt.attempt_id);
          nodes.push({ id: attemptNode, kind: 'attempt', label: attempt.attempt_id, state: attempt.state, detail: attempt.outcome ?? '', project: projectId, seq: seqOf(attempt.last_seq) });
          edges.push({ source: workNode, target: attemptNode, kind: 'attempt' });
          if (attempt.worker_ref) {
            const workerNode = scoped(projectId, 'worker', attempt.worker_ref);
            const aggregate = workers.get(workerNode) ?? { ref: attempt.worker_ref, project: projectId, states: [], count: 0, seq: 0 };
            aggregate.states.push(attempt.state);
            aggregate.count += 1;
            aggregate.seq = Math.max(aggregate.seq, seqOf(attempt.last_seq));
            workers.set(workerNode, aggregate);
            edges.push({ source: workerNode, target: attemptNode, kind: 'assigned' });
          }
        }
      }
    }
  }
  for (const [id, worker] of workers) {
    const state = worker.states.includes('running') ? 'running' : worker.states.includes('queued') ? 'queued' : 'idle';
    nodes.push({ id, kind: 'worker', label: worker.ref, state, detail: `${worker.count} attempt${worker.count === 1 ? '' : 's'}`, project: worker.project, seq: worker.seq });
  }
  return { nodes, edges, warnings };
}
