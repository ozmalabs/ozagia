from ozagia.core import intent_settings, settings


def test_review_apply_readback_and_rollback_on_disposable_repo(tmp_path, monkeypatch):
    monkeypatch.setenv("OZAGIA_USER_CONFIG", str(tmp_path / "user.toml"))
    root = tmp_path / "repo"
    root.mkdir()
    config = settings.repo_config_path(root)
    config.parent.mkdir()
    config.write_text("[ui]\ntheme = 'auto' # retained\n", encoding="utf-8")
    proposal = intent_settings.propose(root, {"ui.theme": "dark"})
    assert proposal.diff and "auto" in proposal.diff and "dark" in proposal.diff
    assert config.read_text().endswith("# retained\n")
    try:
        intent_settings.apply(proposal)
    except settings.SettingsError as exc:
        assert "review" in str(exc)
    else:
        raise AssertionError("unreviewed proposal applied")
    reviewed = intent_settings.review(proposal, reviewed_diff=proposal.diff,
                                      base_digest=proposal.base_digest)
    applied = intent_settings.apply(reviewed)
    assert intent_settings.readback(applied)["ui.theme"]["value"] == "dark"
    assert intent_settings.rollback(applied)["restored"] is True
    assert config.read_text() == "[ui]\ntheme = 'auto' # retained\n"


def test_stale_review_and_apply_are_rejected(tmp_path, monkeypatch):
    monkeypatch.setenv("OZAGIA_USER_CONFIG", str(tmp_path / "user.toml"))
    root = tmp_path / "repo"
    root.mkdir()
    proposal = intent_settings.propose(root, {"ui.theme": "dark"})
    config = settings.repo_config_path(root)
    config.parent.mkdir()
    config.write_text("[ui]\ntheme = 'light'\n", encoding="utf-8")
    try:
        intent_settings.review(proposal, reviewed_diff=proposal.diff,
                               base_digest=proposal.base_digest)
    except settings.SettingsError as exc:
        assert "changed" in str(exc)
    else:
        raise AssertionError("stale proposal reviewed")


def test_rollback_refuses_to_overwrite_later_change(tmp_path, monkeypatch):
    monkeypatch.setenv("OZAGIA_USER_CONFIG", str(tmp_path / "user.toml"))
    root = tmp_path / "repo"
    root.mkdir()
    proposal = intent_settings.propose(root, {"ui.theme": "dark"})
    reviewed = intent_settings.review(proposal, reviewed_diff=proposal.diff,
                                      base_digest=proposal.base_digest)
    applied = intent_settings.apply(reviewed)
    settings.set_value(root, "ui.theme", "light", dry_run=False)
    try:
        intent_settings.rollback(applied)
    except settings.SettingsError as exc:
        assert "changed since apply" in str(exc)
    else:
        raise AssertionError("rollback overwrote a later revision")
