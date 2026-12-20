from copy import deepcopy
from hashlib import sha256

import pytest

from ozagia.core import media_regeneration as m


@pytest.mark.parametrize("fault", ["route", "core", "grant", "duplicate", "unchanged"])
def test_media_regeneration_delta(fault):
    video = dict(contract=m.VIDEO, major=1, min_minor=0)
    core = dict(contract="core", major=1)
    before = dict(manifest=dict(requires=[core, video], routes=["a"]))
    after = deepcopy(before)
    after["manifest"]["requires"].pop()
    assert m.compare(before, after) == [video]
    if fault == "route":
        after["manifest"]["routes"] = ["b"]
    elif fault == "core":
        after["manifest"]["requires"][0]["major"] = True
    elif fault == "grant":
        after["approval"] = True
    elif fault == "duplicate":
        before["manifest"]["requires"].append(video)
    else:
        after = before
    with pytest.raises(ValueError):
        m.compare(before, after)


@pytest.mark.parametrize("fault", ["alias", "extra", "mode", "missing", "changed"])
def test_private_regeneration_outputs(tmp_path, monkeypatch, fault):
    files = {"media/manifest.json": b"{}", "index.json": b"{}"}
    monkeypatch.setattr(m, "OUTPUTS", {k: sha256(v).hexdigest() for k, v in files.items()})
    monkeypatch.setattr(m, "reproduce", lambda *_: files)
    folder = tmp_path / "out"
    with monkeypatch.context() as patch:
        patch.setattr(m, "inspect", lambda root, impact, outputs: outputs)
        assert m.generate(None, folder, None) == files
        with pytest.raises(FileExistsError):
            m.generate(None, folder, None)
    path = folder / "index.json"
    if fault == "alias":
        (tmp_path / "other").hardlink_to(path)
    elif fault == "extra":
        (folder / "unexpected").touch()
    elif fault == "mode":
        folder.chmod(0o755)
    elif fault == "missing":
        path.unlink()
    else:
        path.write_bytes(b"changed")
    impact = dict(
        revision=m.PIN,
        comparison=dict(video_streams_conflict=True, provenance_matches=False),
        acceptance=None,
    )
    with pytest.raises(ValueError):
        m.inspect(None, impact, m.collected(folder))
