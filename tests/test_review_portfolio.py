from pathlib import Path

import pytest

from ozagia.core import connected_fixture, receipt_refresh
from ozagia.core.review_portfolio import current_portfolio


@pytest.mark.parametrize(
    "version,snapshot",
    [(78, connected_fixture.V78), (79, connected_fixture.V79), (80, connected_fixture.V80),
     (81, connected_fixture.V81), (82, connected_fixture.V82)],
)
def test_returns_latest_confirmed_folder(tmp_path, monkeypatch, version, snapshot):
    folder = tmp_path / f"portfolio-v{version}"
    folder.mkdir()
    manifest = folder / "portfolio.json"
    manifest.write_text("{}")
    calls = []
    monkeypatch.setattr(
        receipt_refresh, "confirm_publication", lambda path, value: calls.append((path, value))
    )

    assert current_portfolio(tmp_path) == folder
    assert calls == [(folder, snapshot)]


def test_rejects_relative_or_noncanonical_root(tmp_path):
    with pytest.raises(ValueError):
        current_portfolio(Path("relative"))
    alias = tmp_path / "alias"
    alias.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError):
        current_portfolio(alias)


def test_rejects_missing_unknown_and_leading_zero_versions(tmp_path, monkeypatch):
    with pytest.raises(ValueError):
        current_portfolio(tmp_path)
    (tmp_path / "portfolio-v078").mkdir()
    with pytest.raises(ValueError, match="ambiguous"):
        current_portfolio(tmp_path)
    (tmp_path / "portfolio-v078").rmdir()
    (tmp_path / "portfolio-v77").mkdir()
    monkeypatch.setattr(receipt_refresh, "confirm_publication", lambda *_: pytest.fail("called"))
    with pytest.raises(ValueError, match="supported"):
        current_portfolio(tmp_path)


def test_rejects_symlinked_latest(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "portfolio.json").write_text("{}")
    (tmp_path / "portfolio-v78").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        current_portfolio(tmp_path)


def test_confirmation_failure_rejects_portfolio(tmp_path, monkeypatch):
    folder = tmp_path / "portfolio-v78"
    folder.mkdir()
    (folder / "portfolio.json").write_text("{}")

    def reject(*_):
        raise ValueError("unconfirmed")

    monkeypatch.setattr(receipt_refresh, "confirm_publication", reject)
    with pytest.raises(ValueError, match="unconfirmed"):
        current_portfolio(tmp_path)


def test_detects_publication_race(tmp_path, monkeypatch):
    folder = tmp_path / "portfolio-v78"
    folder.mkdir()
    (folder / "portfolio.json").write_text("{}")

    def publish_successor(*_):
        (tmp_path / "portfolio-v79").mkdir()

    monkeypatch.setattr(receipt_refresh, "confirm_publication", publish_successor)
    with pytest.raises(ValueError, match="changed"):
        current_portfolio(tmp_path)


def test_same_name_replacement(tmp_path, monkeypatch):
    folder = tmp_path / "portfolio-v79"
    folder.mkdir()
    manifest = folder / "portfolio.json"
    manifest.write_text("{}")

    def swap(*_):
        manifest.rename(tmp_path / "old")
        manifest.write_text("{}")

    monkeypatch.setattr(receipt_refresh, "confirm_publication", swap)
    with pytest.raises(ValueError, match="changed"):
        current_portfolio(tmp_path)
    (tmp_path / "portfolio-v80").touch()
    with pytest.raises(ValueError, match="directory"):
        current_portfolio(tmp_path)
