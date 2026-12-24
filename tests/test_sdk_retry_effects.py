import pytest

from ozagia.integrations.ozma import sdk_storage_verifier as verifier, storage_isolation as iso


def test_superseded_receipt_controls_are_distinct():
    blob, count, name = verifier.CASES[iso.REVOCATION_BLOB]
    assert blob == iso.HEAD_BLOB and count == 14 and iso.HEAD_TEST.endswith("." + name)
    source = b"            return outcome\n"
    assert b"self.heads[item] = outcome[1]" in iso.restore_old_head(source)
    fault = verifier.control(source, count, name)
    assert b"self.values[item, 'extra']" in fault and b"self.heads[item] =" not in fault
    for bad in (b"", source * 2):
        with pytest.raises(PermissionError):
            iso.restore_old_head(bad)
        with pytest.raises(PermissionError):
            verifier.control(bad, count, name)


def test_quota_retry_checks_both_head_and_hidden_writes():
    blob, count, name = verifier.CASES[iso.HEAD_BLOB]
    assert blob == iso.QUOTA_BLOB and count == 15 and iso.QUOTA_TEST.endswith('.' + name)
    source = b'            return outcome\n'
    assert b'self.heads[item]' in iso.quota_write(source)
    fault = verifier.control(source, count, name)
    assert b"self.values[item, 'orphan']" in fault and b'self.heads' not in fault
    for bad in (b'', source * 2):
        with pytest.raises(PermissionError):
            iso.quota_write(bad)
        with pytest.raises(PermissionError):
            verifier.control(bad, count, name)
    with pytest.raises(PermissionError):
        verifier.control(source, 14, name)
