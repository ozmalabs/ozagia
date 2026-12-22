import { describe, expect, it } from 'vitest';
import { buildGraph } from '../src/lib/operations-graph';
import { operationsSource, views } from '../src/lib/studio-source';
import { compose, cues, encodeCapture, readDocument } from '../src/lib/graph-programs';
import type { ProjectsPayload } from '../src/lib/types';

const payload: ProjectsPayload = {
  projects: [{
    project: { project_id: 'p/one', name: 'Project One' },
    source: { journal_state: 'present', cursor: 42 },
    linked_intents: [{
      intent_id: 'goal', state: 'active', revision: 1, revision_hash: 'h', requested_outcome: 'Ship it',
      created_at: 1, updated_at: 2, last_event: { seq: 17, record_id: 'r', event: 'work.created', timestamp: 3 },
      current_revision_work: [
        { work_id: 'build', title: 'Build', state: 'running', depends_on: ['design'], blocked_by: [] },
        { work_id: 'design', title: 'Design', state: 'completed', depends_on: [], blocked_by: [] },
      ],
    }], standalone_intents: [],
  }],
};

describe('buildGraph', () => {
  it('replays sampled worker transitions through Studio without exposing private details', () => {
    const source = operationsSource();
    const data = structuredClone(payload);
    const work = data.projects[0].linked_intents[0].current_revision_work![0];
    work.attempts = [{attempt_id:'job',worker_ref:'operator',state:'queued',last_seq:5}];
    source.read(data,1000);
    work.attempts[0].state='running';
    work.attempts[0].last_seq=6;
    source.read(data,6000);
    const capture=encodeCapture(source.frames());
    expect(capture).not.toContain('"detail"');
    const [first,second]=readDocument(capture);
    expect(second.at-first.at).toBe(5000);
    const worker=second.snapshot.graph.nodes.find(n=>n.kind==='worker')!;
    expect(worker.state).toBe('running');
    expect(cues(first.snapshot,second.snapshot)).toContainEqual(expect.objectContaining({id:worker.id,kind:'state'}));
    expect(cues(second.snapshot,first.snapshot)).toEqual([]);
  });
  it('retains only bounded, fresh, authorized history without owner details', () => {
    const source = operationsSource();
    const data = structuredClone(payload);
    for (let i=1; i<=26; i++) source.read(data,i);
    expect(source.frames()).toHaveLength(24);
    expect(source.frames()[0].at).toBe(3);
    data.projects[0].source.stale_snapshot=true;
    source.read(data,27);
    expect(source.frames()).toHaveLength(0);
    data.projects[0].source.stale_snapshot=false;
    source.read(data,28);
    data.projects[0].project.project_id='replacement';
    source.read(data,29);
    expect(source.frames().map(f=>f.at)).toEqual([29]);
    source.reset();
    expect(source.frames()).toHaveLength(0);
  });
  it('keeps owner detail outside Studio, and resets pulses on stale reads and scope changes', () => {
    const source = operationsSource();
    const data = structuredClone(payload);
    const work = data.projects[0].linked_intents[0].current_revision_work![0];
    work.attempts = [{attempt_id:'t1',worker_ref:'alpha',state:'running',last_seq:4}];
    const first = source.read(data);
    expect(first.changed.size).toBe(0);
    const scene = compose(first.snapshot.graph, views.Workers, {width:400,height:300});
    expect(scene.marks).toHaveLength(1);
    const worker = scene.marks[0].node;
    expect(worker.detail).toBeUndefined();
    expect(first.details.get(worker.id)).toBe('1 attempt');
    work.attempts[0].last_seq=5;
    expect(source.read(data).changed.has(worker.id)).toBe(true);
    expect(source.read(data).changed.size).toBe(0);
    data.projects[0].source.stale_snapshot=true;
    work.attempts[0].last_seq=6;
    expect(source.read(data).changed.size).toBe(0);
    source.reset();
    data.projects[0].source.stale_snapshot=false;
    expect(source.read(data).changed.size).toBe(0);
    data.projects[0].project.project_id='new';
    expect(source.read(data).changed.size).toBe(0);
  });
  it('builds scoped containment and dependency edges with real event sequence', () => {
    const graph = buildGraph(payload);
    const intent = graph.nodes.find((node) => node.kind === 'intent');
    expect(intent?.seq).toBe(17);
    expect(graph.nodes.map((node) => node.kind)).toEqual(['project', 'intent', 'work', 'work']);
    expect(graph.edges.filter((edge) => edge.kind === 'contains')).toHaveLength(3);
    const prerequisite = graph.nodes.find((node) => node.kind === 'work' && node.label === 'Design')!;
    const dependent = graph.nodes.find((node) => node.kind === 'work' && node.label === 'Build')!;
    expect(graph.edges).toContainEqual({ source: prerequisite.id, target: dependent.id, kind: 'depends' });
    expect(graph.warnings).toEqual([]);
  });

  it('warns on unavailable, stale, truncated and missing dependency data without inventing nodes', () => {
    const incomplete: ProjectsPayload = { projects: [{
      project: { project_id: 'p', name: 'P' }, source: { journal_state: 'unavailable', stale_snapshot: true }, error: 'read failed',
      linked_intents: [{ intent_id: 'i', state: 'active', revision: 1, revision_hash: 'x', requested_outcome: 'I', created_at: 0, updated_at: 0,
        current_revision_work: [{ work_id: 'w', title: 'W', state: 'queued', blocked_by: ['missing'] }],
        current_revision_work_omitted: 2 } as ProjectsPayload['projects'][number]['linked_intents'][number]], standalone_intents: [],
    }] };
    const graph = buildGraph(incomplete);
    expect(graph.nodes.map((node) => node.id)).toHaveLength(3);
    expect(graph.edges.some((edge) => edge.kind === 'depends')).toBe(false);
    expect(graph.warnings).toHaveLength(4);
  });

  it('does not fabricate attempts or workers from the projects endpoint summary rows', () => {
    const graph = buildGraph(payload);
    expect(graph.nodes.some((node) => node.kind === 'attempt' || node.kind === 'worker')).toBe(false);
    expect(graph.edges.some((edge) => edge.kind === 'attempt' || edge.kind === 'assigned')).toBe(false);
  });

  it('uses real current-revision attempts, deduplicates workers per project, and aggregates activity state', () => {
    const withAttempts = structuredClone(payload);
    const work = withAttempts.projects[0].linked_intents[0].current_revision_work![0];
    work.attempts = [
      { attempt_id: 'a-running', state: 'running', outcome: null, worker_ref: 'worker/shared', last_seq: 31, revision_current: true },
      { attempt_id: 'a-queued', state: 'queued', outcome: null, worker_ref: 'worker/shared', last_seq: 32, revision_current: true },
      { attempt_id: 'old', state: 'running', outcome: null, worker_ref: 'stale-worker', last_seq: 33, revision_current: false },
    ];
    const graph = buildGraph(withAttempts);
    const workers = graph.nodes.filter((node) => node.kind === 'worker');
    expect(workers).toHaveLength(1);
    expect(workers[0]).toMatchObject({ label: 'worker/shared', state: 'running', detail: '2 attempts', seq: 32 });
    expect(graph.nodes.filter((node) => node.kind === 'attempt').map((node) => node.id)).toHaveLength(2);
    expect(graph.edges.filter((edge) => edge.kind === 'assigned')).toHaveLength(2);
  });

  it('sets workers idle when their attempts are terminal and keeps workers project-scoped', () => {
    const otherProject = structuredClone(payload.projects[0]);
    otherProject.project.project_id = 'other';
    otherProject.linked_intents[0].current_revision_work![0] = {
      ...otherProject.linked_intents[0].current_revision_work![0],
      attempts: [{ attempt_id: 'done', state: 'terminal', outcome: 'success', worker_ref: 'same', last_seq: 9, revision_current: true }],
    };
    const graph = buildGraph({ projects: [otherProject] });
    expect(graph.nodes.find((node) => node.kind === 'worker')).toMatchObject({ state: 'idle', detail: '1 attempt' });
    expect(graph.nodes.filter((node) => node.kind === 'attempt')).toHaveLength(1);
  });
});
