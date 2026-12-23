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
