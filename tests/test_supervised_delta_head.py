import sqlite3
from contextlib import closing

import pytest

from ozagia.core.outcomes import OutcomeStore, OutcomeStoreError
from ozagia.core.outcomes import store as journal

def test_projection_keeps_original_writer():
    from hashlib import sha256
    from pathlib import Path
    assert OutcomeStore._execute is journal.OutcomeStore._execute
    assert sha256(Path(journal.__file__).read_bytes()).hexdigest() == '3d84ef2e7a9caa1c07506be359518e36d3e6d7d114dc0e9836fd081d70bff996'


def test_projection_recovers_without_repeating_work(tmp_path):
    store = OutcomeStore(tmp_path)
    assert store.delta_head() is None
    store.submit_intent('first', intent_id='one')
    first = store.delta_head('one')
    store.submit_intent('second', intent_id='two')
    second = store.delta_head()
    assert first != second
    raw = store.journal.read_bytes()
    path = store.directory / 'ozmadelta.sqlite3'
    with closing(sqlite3.connect(path)) as db, db:
        db.execute('UPDATE ozagia_events SET point=? WHERE intent=?', ('0'*64,'one'))
    assert OutcomeStore(tmp_path).delta_head('one') == first
    assert store.delta_head('two') == second
    with closing(sqlite3.connect(path)) as db:
        assert db.execute('SELECT count(*) FROM delta_ledger').fetchone() == (2,)
    path.unlink()
    assert store.delta_head() == second
    assert store.journal.read_bytes() == raw
    with pytest.raises(OutcomeStoreError):
        store.delta_head('absent')
    store.journal.write_bytes(raw + b'{')
    with pytest.raises(OutcomeStoreError, match='torn'):
        store.delta_head()
    assert store.journal.read_bytes() == raw + b'{'


def test_projection_rejects_linked_ledger(tmp_path):
    store = OutcomeStore(tmp_path)
    store.submit_intent('qualification', intent_id='one')
    target = tmp_path/'untouched'
    target.write_bytes(b'unchanged')
    (store.directory/'ozmadelta.sqlite3').symlink_to(target)
    with pytest.raises(OutcomeStoreError):
        store.delta_head()
    assert target.read_bytes() == b'unchanged'
