import hashlib
import json

import pytest

from ozagia.integrations.ozma import retained_publication as retained


@pytest.mark.parametrize('fault', ['none', 'paused', 'pin', 'moved', 'changed', 'replaced', 'completed', 'other'])
def test_only_missing_hosted_comparison(tmp_path, monkeypatch, fault):
    m = retained.merge_dependents
    sdk = tmp_path / 'sdk'
    sdk.mkdir()
    report = tmp_path / 'saved'
    plan = tmp_path / 'plan'
    plan.touch()
    base = 'a' * 40
    previous = dict(status='matched', base=base, revision='b' * 40)
    checks = dict(sdk_integration=previous, prepared={})
    if fault == 'completed':
        checks['sdk_hosted'] = {}
    row = dict(integration='matched', merge='merge', tree='tree', acceptance=None,
               dispatch_authorized=False, local_tests=dict(status='matched', merge='merge', tree='tree'),
               dependents=dict(status='held', checks=checks, holds=dict(sdk_hosted=dict(
                   reason='other' if fault == 'other' else 'PublicationUnavailable'))))
    report.write_text(json.dumps(row))
    checksum = hashlib.sha256(report.read_bytes()).hexdigest()
    if fault == 'paused':
        (tmp_path / 'PAUSE').touch()
    if fault == 'pin':
        checksum = '0' * 64
    calls = []
    monkeypatch.setattr(m, 'original', lambda *args: base.encode())

    def compare(*args):
        calls.append('compare')
        if fault == 'moved' or (fault == 'changed' and len(calls) > 1):
            return {}
        return previous

    def hosted(match, coordinates, guard):
        calls.append('hosted')
        if fault == 'replaced':
            plan.unlink()
            plan.write_text('different')
        guard()
        return dict(verified=True)

    monkeypatch.setattr(m, 'compare_integration', compare)
    monkeypatch.setattr(m, 'hosted_comparison', hosted)
    args = (report, checksum, (sdk, base), (tmp_path, plan, 'pin'), lambda: None)
    if fault == 'none':
        result = retained.reconcile(*args)
        assert calls == ['compare', 'hosted', 'compare']
        assert result['sdk_hosted']['verified'] and not result['live_handover']
        assert 'dependents' not in result and result['approval'] is None
    else:
        with pytest.raises(PermissionError):
            retained.reconcile(*args)
    assert json.loads(report.read_bytes()) == row
