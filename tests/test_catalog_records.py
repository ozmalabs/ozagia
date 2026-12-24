import pytest

from ozagia.integrations.ozma.catalog_records import expected


@pytest.mark.parametrize('fault', ['none', 'delivery', 'edition', 'media', 'storage', 'ozmaos',
                                   'duplicate', 'order', 'consumer', 'controller', 'held'])
def test_record_order_and_dependencies(fault):
    def job(name):
        return dict(record=name, revision='sdk', status='held' if fault == name else 'passed')

    names = ['C2', 'C0', 'C1', 'C3', 'Q1', 'D0.1']
    ranked = [dict(task='sdk:' + key) for key in [*names, 'G08']]
    readers = dict(checks={key: job(key) for key in [*names, 'lease', 'aperture']},
                   held=['C0'] if fault == 'held' else [], ranked=ranked[::-1] if fault == 'order' else ranked)
    event = dict(record='root', revision='sdk', storage=job('storage'), proposal=job('proposal'),
                 consumer=dict(revision='other' if fault == 'consumer' else 'sdk'),
                 ozmaos=dict(job('ozmaos'), sdk_revision='sdk'), portfolio_readers=readers,
                 media=dict(job('media'), controller='base', delivery=dict(job('delivery'), controller='base'),
                            edition=dict(job('edition'), controller='other' if fault == 'controller' else 'base')))
    if fault == 'duplicate':
        readers['checks']['C0']['record'] = 'root'
    if fault != 'none':
        with pytest.raises(PermissionError):
            expected(event, ranked)
        return
    jobs = expected(event, ranked)
    assert [item['record'] for _, item, _ in jobs[7:]] == [*names, 'lease', 'aperture']
    assert [parent for _, _, parent in jobs] == [None, 'root', 'storage', 'root', 'media', 'media'] + ['root'] * 9
