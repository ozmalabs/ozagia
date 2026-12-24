import pytest

from ozagia.integrations.ozma import sdk_aperture as aperture


@pytest.mark.parametrize('fault', ['none', 'lost', 'duplicate', 'type', 'reverse', 'drift'])
def test_replacement_inventory(fault):
    from itertools import product

    rows = {ref: [] for ref in aperture.MODELS}
    for first, last, removed in product(range(1,8), range(1,8), (1,2,4)):
        current = not bool(last & removed)
        rows[aperture.CURRENT].append([first,last,removed,current])
        rows[aperture.BASE].append([first,last,removed,current and not bool(first & removed)])
    old = rows[aperture.BASE]
    if fault == 'none':
        report = aperture.assess(rows)
        assert len(report['changes']) == 36 and [1,2,1] in report['changes']
        assert report['review_required'] and report['acceptance'] is None
        return
    if fault == 'lost':
        old.pop()
    elif fault == 'duplicate':
        old[0] = old[1]
    elif fault == 'reverse':
        rows[aperture.CURRENT],rows[aperture.BASE] = old,rows[aperture.CURRENT]
    elif fault == 'type':
        old[0][-1] = 0
    else:
        old[0][-1] = True
    with pytest.raises(PermissionError):
        aperture.assess(rows)


@pytest.mark.parametrize('mode', ['STOP', 'PAUSE', 'laws'])
def test_guarded_inputs(tmp_path, monkeypatch, mode):
    if mode != 'laws':
        (tmp_path/mode).touch()
    monkeypatch.setattr(aperture,'original',lambda *args: b'changed')
    with pytest.raises(PermissionError):
        aperture.compare(tmp_path,lambda: None)
