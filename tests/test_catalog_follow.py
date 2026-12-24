import pytest

from ozagia.integrations.ozma.catalog_follow import once


@pytest.mark.parametrize('fault', ['none', 'interrupt', 'pause', 'different', 'lost', 'changed', 'partial', 'orphan'])
def test_one_catalog_selection(tmp_path, fault):
    calls = []
    request = ['scope', 'pin']

    def execute():
        calls.append(1)
        if fault == 'interrupt':
            raise TimeoutError
        if fault == 'pause':
            (tmp_path / 'PAUSE').touch()
        return dict(status='passed')

    def guard():
        if (tmp_path / 'PAUSE').exists():
            raise PermissionError

    def run():
        return once(tmp_path, 'event', request, execute, guard)

    if fault == 'orphan':
        (tmp_path / 'event.json').touch()
        with pytest.raises(PermissionError):
            run()
        assert not calls
        return
    if fault in ('interrupt', 'pause'):
        with pytest.raises(TimeoutError if fault == 'interrupt' else PermissionError):
            run()
        if fault == 'pause':
            (tmp_path / 'PAUSE').unlink()
    else:
        path, pin = run()
        if fault == 'none':
            assert run() == (path, pin) and calls == [1]
            return
        if fault == 'different':
            request[0] = 'another'
        if fault == 'lost':
            path.unlink()
        if fault == 'changed':
            path.write_bytes(b'{}')
        if fault == 'partial':
            (tmp_path / 'event.complete').unlink()
    with pytest.raises(PermissionError):
        run()
    assert calls == [1]
