import pytest
from ozagia.integrations.ozma import product_readback as check


@pytest.mark.parametrize('fault', ['none', 'scope', 'prior', 'successor', 'stale_denied', 'overlap_denied',
                                   'approval', 'dispatch_authorized'])
def test_read_transfer(fault):
    prior = dict(prior=12, scope='a'*64)
    claim = dict(prior, successor=13, stale_denied=True, overlap_denied=True, approval=None,
                 dispatch_authorized=False, acceptance=None)
    if fault == 'none':
        check.transfer(prior, claim)
    else:
        claim[fault] = 12 if fault == 'successor' else 'changed'
        with pytest.raises(PermissionError):
            check.transfer(prior, claim)


@pytest.mark.parametrize('fault', ['none', 'start', 'json', 'complete'])
def test_product_digest_chain(tmp_path, fault):
    binding = ['source', 'parent']
    raw = b'{"status":"verified"}'
    pin = check.sha256(raw).hexdigest()
    files = {'media.start': check.encode(binding), 'media.json': raw,
             'media.complete': check.digest([binding, pin]).encode()}

    def read(path):
        return files[path.name]

    if fault == 'none':
        assert check.completed(tmp_path, 'media', binding, read) == ({'status': 'verified'}, pin)
    else:
        files['media.' + fault] = b'{}'
        with pytest.raises(PermissionError):
            check.completed(tmp_path, 'media', binding, read)
