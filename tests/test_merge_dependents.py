import pytest
from ozagia.integrations.ozma import merge_dependents as m


@pytest.mark.parametrize(
    "fault",
    ["none", "disabled", "blocked", "wrong_base", "wrong_tree", "unverified", "published", "pause"],
)
def test_storage_after_merge(tmp_path, monkeypatch, fault):
    from ozagia.integrations.ozma import sdk_integration, sdk_storage_verifier

    base = "a" * 40
    tree = "b" * 40
    merged = dict(merge="d" * 40, local_tests=dict(status="matched", inventory="checked"))
    event = dict(
        status="passed",
        revision=base,
        task="verify",
        consumer=dict(provider="local-mock"),
        storage=dict(status="passed"),
    )
    monkeypatch.setattr(m, "original", lambda *_: base.encode())
    monkeypatch.setattr(m.sdk_events, "wake", lambda *a, **kw: event)
    monkeypatch.setattr(m.sdk_events, "git_inputs", lambda root: {root / "PAUSE"})
    calls = []

    def prepare(root, *, review, stopped, event):
        assert review is sdk_storage_verifier.review and event["revision"] == base and not stopped()
        with pytest.raises(ValueError), m.sdk_events.owner(root):
            pytest.fail("second owner")
        calls.append(root)
        if fault == "blocked":
            raise PermissionError()
        if fault == "pause":
            (root / "PAUSE").touch()
        return dict(
            base=base,
            tree=tree,
            assessment=dict(verified=fault != "unverified"),
            local=dict(
                rollback_revision="c" * 40 if fault == "wrong_base" else base,
                readback=dict(integrated_tree="e" * 40 if fault == "wrong_tree" else tree),
                published=fault == "published",
            ),
        )

    monkeypatch.setattr(sdk_integration, "_prepare_owned", prepare)

    def run():
        return m.run(
            merged, (tmp_path, base), None, None, lambda: None, prepare=fault != "disabled"
        )

    if fault == "pause":
        with pytest.raises(PermissionError):
            run()
        return
    result = run()
    assert result["status"] == ("passed" if fault in ("none", "disabled") else "held")
    assert ("prepared" in result["checks"]) == (fault == "none") and bool(calls) == (
        fault != "disabled"
    )
    assert result["checks"]["storage"]["status"] == "passed" and not result["dispatch_authorized"]


@pytest.mark.parametrize(
    "mode",
    [
        "none",
        "tests",
        "wrong_sdk",
        "busy",
        "paused",
        "wrong_media",
        "wrong_os",
        "moved",
        "hls",
        "stop",
    ],
)
def test_merge_check_scope(tmp_path, monkeypatch, mode):
    merged = dict(
        merge="d" * 40,
        local_tests=dict(status="held" if mode == "tests" else "matched", inventory="digest"),
    )
    sdk, media, osroot = [tmp_path / n for n in ("sdk", "media", "os")]
    heads = {sdk: "a" * 40, media: "b" * 40, osroot: "c" * 40}
    for path in heads:
        path.mkdir()
    targets = [(path, rev) for path, rev in heads.items()]
    monkeypatch.setattr(m, "original", lambda root, *args: heads[root].encode())
    if mode == "wrong_sdk":
        heads[sdk] = "0" * 40
    if mode == "wrong_media":
        heads[media] = "0" * 40
    if mode == "wrong_os":
        heads[osroot] = "0" * 40
    if mode == "paused":
        (osroot / "PAUSE").touch()
    calls = []

    def wake(root, checkpoint, pins, **options):
        calls.append(root)
        checkpoint()
        assert set(pins) == set(options)
        for k, path in options.items():
            assert pins[k] == heads[path]
        if mode == "moved":
            heads[osroot] = "0" * 40
        if mode == "stop":
            (sdk / "STOP").touch()
        return dict(
            revision=heads[sdk],
            status="passed",
            task="verify",
            consumer=dict(provider="local-mock"),
            storage=dict(status="passed"),
            media=dict(
                status="passed",
                controller=heads[media],
                delivery=dict(status="held" if mode == "hls" else "passed"),
            ),
            ozmaos=dict(status="passed", revision=heads[osroot]),
        )

    monkeypatch.setattr(m.sdk_events, "wake", wake)

    def run():
        return m.run(merged, *targets, lambda: None)

    if mode == "busy":
        with m.sdk_events.owner(sdk), pytest.raises(ValueError):
            run()
        assert not calls
    elif mode in ("wrong_sdk", "stop"):
        with pytest.raises(PermissionError):
            run()
        assert len(calls) == int(mode == "stop")
    else:
        result = run()
        assert not result["dispatch_authorized"] and not result["live_handover"]
        assert result["status"] == ("passed" if mode == "none" else "held")
        if mode == "tests":
            assert not calls
        elif mode != "none":
            assert list(result["holds"]) == [
                "media" if mode in ("wrong_media", "hls") else "ozmaos"
            ]


@pytest.mark.parametrize("kind", ["media", "os"])
def test_recheck_pin_before_selection(tmp_path, monkeypatch, kind):
    from ozagia.integrations.ozma import sdk_media, sdk_os

    monkeypatch.setattr(sdk_media, "head", lambda root: "b" * 40)
    monkeypatch.setattr(sdk_os.leases.delivery, "original", lambda *args: b"b" * 40)
    with pytest.raises(PermissionError):
        if kind == "media":
            sdk_media.follow(
                None, "parent", tmp_path, "sdk", lambda: "sdk", tmp_path, expected="a" * 40
            )
        else:
            sdk_os.follow(None, "parent", "sdk", lambda: "sdk", tmp_path, expected="a" * 40)
