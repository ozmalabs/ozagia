"""Exercise exclusion and release independently from hosted CI routing tests."""
import shutil

import pytest

from ozagia.integrations.ozma.sdk_premerge import capacity_slot


@pytest.mark.parametrize('wait', [False, True])
def test_delivery_capacity_excludes_a_second_owner(tmp_path, wait):
    if wait and not (shutil.which('inotifywait') and shutil.which('setpriv')):
        pytest.skip('Linux event monitor unavailable')
    lock = tmp_path / 'heavy.lock'
    lock.touch()
    controls = tmp_path / 'controls'
    controls.mkdir(mode=0o700)
    with capacity_slot(lock, tmp_path, controls, wait):
        with pytest.raises(BlockingIOError), capacity_slot(lock, tmp_path, controls, False):
            pytest.fail('overlapping owner')
    with capacity_slot(lock, tmp_path, controls, False) as acquired:
        assert acquired.st_ino == lock.stat().st_ino
