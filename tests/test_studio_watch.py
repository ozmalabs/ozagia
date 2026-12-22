import threading
import time

import pytest

from ozagia.studio_watch import JournalWatch


def test_inotify_wakes_before_timeout(tmp_path):
    journal = tmp_path / 'journal.jsonl'
    journal.write_text('')
    watcher = JournalWatch(journal)
    if not watcher.event_driven:
        pytest.skip('inotify unavailable')
    result = []
    thread = threading.Thread(target=lambda: result.append(watcher.wait(1.5)))
    thread.start()
    time.sleep(0.05)
    with journal.open('ab') as stream:
        stream.write(b'{}\n')
    thread.join(1)
    watcher.close()
    assert result == [True]


def test_polling_fallback(tmp_path, monkeypatch):
    journal = tmp_path / 'journal.jsonl'
    journal.write_text('')
    watcher = JournalWatch(journal, poll_interval=0.001)
    watcher.close()
    monkeypatch.setattr('ozagia.studio_watch.os.name', 'nt')
    fallback = JournalWatch(journal, poll_interval=0.001)
    assert not fallback.event_driven
    assert fallback.wait(0.02) is False
    fallback.close()
