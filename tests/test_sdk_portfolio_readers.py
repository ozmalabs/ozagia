import pytest

from ozagia.integrations.ozma import sdk_portfolio_readers as readers


@pytest.mark.parametrize('fault',['none','blocked','revision','stale','duplicate','queue','membership','dependency'])
def test_supported_evidence_only(fault):
    first = readers.PREFIX+'C2'
    second = readers.PREFIX+'C0'
    tasks = [dict(id=key,project=key.split(':')[0],source_revision_state='current',blockers=[])
             for key in (second,first,readers.G08,'ozmastudio:delivery:R03','ozma-sdk:meta:G07')]
    graph = dict(snapshot_digest='snapshot',tasks=tasks,edges=[dict(kind='depends_on',**{'from':second,'to':first})],
                 members=[dict(id=name,state='ready',revision=readers.CURRENT) for name in ('ozma-sdk','ozma-sdk-coherence')])
    queue = dict(snapshot_digest='snapshot',verified_done=[],candidates=tasks[1:])
    if fault=='none':
        assert readers.rank(graph,queue)==[dict(task=first,affected=2),dict(task=readers.G08,affected=1)]
        return
    if fault=='blocked':
        tasks[1]['blockers']=['missing']
    elif fault=='revision':
        graph['members'][1]['revision']='old'
    elif fault=='stale':
        tasks[1]['source_revision_state']='stale'
    elif fault=='duplicate':
        queue['candidates'].append(tasks[1])
    elif fault=='queue':
        queue['snapshot_digest']='old'
    elif fault=='membership':
        graph['members'][0]['state']='unknown'
    else:
        queue['candidates'].append(tasks[0])
    with pytest.raises((PermissionError,ValueError)):
        readers.rank(graph,queue)


@pytest.mark.parametrize('marker',['STOP','PAUSE'])
def test_portfolio_pause_before_import(tmp_path, marker):
    folder = tmp_path/'portfolio-v80'
    folder.mkdir()
    (tmp_path/'ozagia-rounds').mkdir()
    (tmp_path/'ozagia-rounds'/marker).touch()
    with pytest.raises(PermissionError):
        readers.select(folder,lambda:None)
