"""Project-scoped journey requirements, with no execution or implicit acceptance."""
from .core.journeys import Journey
from .native_projects_comments import task_preview, append_reviewed

KIND = 'project_work.journey_defined'


def example():
    actors = [('author', 'agent', 'Handbook author'), ('index', 'service', 'Documentation index'),
              ('reviewer', 'human', 'Reviewer')]
    states = [('draft', 'Draft ready', 'step'), ('review', 'Awaiting review', 'step'),
              ('queued', 'Indexing requested', 'step'), ('published', 'Discoverable', 'success'),
              ('withdrawn', 'Withdrawn', 'cancel'), ('failed', 'Index unavailable', 'failure')]
    edges = [('submit', 'draft', 'review', 'author', 'Submit draft', 'Review identifies the exact revision'),
             ('revise', 'review', 'draft', 'reviewer', 'Request changes', 'Draft returns to author'),
             ('approve', 'review', 'queued', 'reviewer', 'Approve', 'Approved revision enters the queue'),
             ('withdraw', 'review', 'withdrawn', 'author', 'Withdraw', 'No publication occurs'),
             ('index_ok', 'queued', 'published', 'index', 'Index revision', 'Search returns the approved revision'),
             ('index_error', 'queued', 'failed', 'index', 'Report failure', 'Owner sees an indexing incident')]
    return Journey(dict(type='user_journey.v1', id='handbook', title='Publish searchable instructions', entry='draft',
                        actors=[dict(id=k, kind=t, role=r) for k, t, r in actors],
                        nodes=[dict(id=k, label=label, outcome=o) for k, label, o in states],
                        edges=[dict(id=k, source=s, target=t, actor=a, action=x, expected=e)
                               for k, s, t, a, x, e in edges]))


def _data(work, graph):
    return dict(project_id=work.project_ref, project_link_id=work.project_link_id, work_id=work.work_id,
                revision_hash=work.revision_hash, graph=graph.document(), graph_revision=graph.revision)


def define(owner, work_id, graph):
    """Seed only the disposable project using its existing owner and journal checks."""
    def preview(state):
        return task_preview(owner, state, work_id, 'define_journey', graph.id, lambda w, _: _data(w, graph))
    proposal = preview(owner.store.materialize())
    append_reviewed(owner, proposal, KIND, preview)


def requirements(state, work_id):
    work = state.work[work_id]
    result = {}
    for record in state.records:
        if (record.event != 'event.appended' or record.intent_id != work.intent_id
                or record.payload.get('kind') != KIND):
            continue
        data = record.payload['data']
        if (data.get('work_id'), data.get('project_id'), data.get('project_link_id'), data.get('revision_hash')) != (
                work_id, work.project_ref, work.project_link_id, work.revision_hash):
            continue
        graph = Journey(data['graph'])
        if data != _data(work, graph):
            raise ValueError('Journey evidence changed')
        result[graph.id] = graph
    return result


def page(graph, node, row):
    rows = []
    for key in sorted(graph.nodes, key=graph.levels.get):
        if node and node != key:
            continue
        item = graph.nodes[key]
        outgoing = [e for e in graph.edges.values() if e['source'] == key]
        def detail(edge):
            actor = graph.actors[edge['actor']]
            target = graph.nodes[edge['target']]['label']
            return f"{actor['role']} ({actor['kind']}) · {edge['action']} → {target} · Expected: {edge['expected']}"
        if node:
            rows.append(row('overview', 'Return to graph', f"{item['label']} · {item['outcome']} · {graph.revision}"))
            rows.extend(row('edge:' + e['id'], e['action'], detail(e)) for e in outgoing)
        else:
            targets = list(dict.fromkeys('node:' + e['target'] for e in outgoing))
            roles = sorted({graph.actors[e['actor']]['kind'] for e in outgoing})
            summary = ' · '.join([item['outcome'], f'Transitions: {len(outgoing)}', *roles])
            rows.append(row('node:' + key, item['label'], summary,
                            level=graph.levels[key], links=targets))
    return dict(title=f'Journey · {graph.title} · requirement only', rows=rows, show_details=True,
                **({} if node else dict(layout='graph')))
