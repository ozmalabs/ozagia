"""Read snapshots are shared between read-only calls but never go stale."""
from __future__ import annotations

import os

import pytest

from ozagia.core.outcomes import OutcomeStore
from ozagia.core.outcomes import store as store_module
from ozagia.core.outcomes.errors import OutcomeIntegrityError


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "_read_cache", {})
    value = OutcomeStore(tmp_path, actor="tester")
    value.submit_intent("First", intent_id="one", idempotency_key="k1")
    return value


def _count_scans(monkeypatch):
    calls = []
    real = store_module._scan_journal

    def counting(path):
        calls.append(path)
        return real(path)

    monkeypatch.setattr(store_module, "_scan_journal", counting)
    return calls


def test_repeated_reads_share_one_validated_scan(store, monkeypatch):
    calls = _count_scans(monkeypatch)
    for _ in range(5):
        store.inspect("one")
        store.list_active()
        store.ready_work("one")
    assert len(calls) == 1


def test_a_write_is_visible_to_the_next_read(store, monkeypatch):
    assert store.list_active()["cursor"] == 1
    calls = _count_scans(monkeypatch)
    store.submit_intent("Second", intent_id="two", idempotency_key="k2")
    # The write scanned under the lock rather than trusting the cache.
    assert len(calls) >= 1
    assert store.list_active()["cursor"] == 2
    assert store.inspect("two")["intent"]["intent_id"] == "two"


def test_tampering_is_caught_once_the_snapshot_expires(store, monkeypatch):
    store.submit_intent("Second", intent_id="two", idempotency_key="k2")
    store.inspect("one")
    journal = store.journal
    info = os.stat(journal)
    data = journal.read_bytes()
    # Flip one character in the first record without changing size, tail or mtime.
    first_end = data.index(b"\n")
    index = data.index(b"First", 0, first_end)
    journal.write_bytes(data[:index] + b"Fiest" + data[index + 5:])
    os.utime(journal, ns=(info.st_atime_ns, info.st_mtime_ns))
    monkeypatch.setattr(store_module, "_READ_CACHE_TTL_S", 0.0)
    with pytest.raises(OutcomeIntegrityError):
        store.inspect("one")


def test_equal_sized_rewrite_with_the_same_mtime_changes_the_key(store):
    journal = store.journal
    key = store_module._file_key(journal)
    info = os.stat(journal)
    data = journal.read_bytes()
    journal.write_bytes(data[:-2] + b"X\n")
    os.utime(journal, ns=(info.st_atime_ns, info.st_mtime_ns))
    assert store_module._file_key(journal) != key


def test_materialize_returns_a_state_the_caller_owns(store):
    first = store.materialize()
    second = store.materialize()
    assert first is not second
    _, shared = store._read_state()
    assert first is not shared
