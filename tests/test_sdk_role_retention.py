import subprocess
import pytest
from ozagia.core import sdk_role_retention as retention


def test_real_git_ancestry_and_file_modes(tmp_path, monkeypatch):
    def git(*args):
        return (
            subprocess.check_output(
                [
                    "git",
                    "-C",
                    tmp_path,
                    "-c",
                    "user.name=test",
                    "-c",
                    "user.email=test@example.org",
                    "-c",
                    "commit.gpgsign=false",
                    *args,
                ]
            )
            .decode()
            .strip()
        )

    def commit():
        git("add", "-A")
        git("commit", "-qm", "change")
        return git("rev-parse", "HEAD")

    git("init", "-q", "--template=")
    (tmp_path / "other").write_text("earlier")
    earlier = commit()
    file = tmp_path / "role.py"
    file.write_text("raise AssertionError")
    base = commit()
    monkeypatch.setattr(retention, "RENEWAL", base)
    monkeypatch.setattr(retention, "FILES", {"role.py": git("rev-parse", base + ":role.py")})
    (tmp_path / "other").write_text("after")
    later = commit()
    result = retention.compare(tmp_path, later)
    assert (
        result["retained"] and result["candidate_ci"] is None and not result["dispatch_authorized"]
    )
    with pytest.raises(subprocess.CalledProcessError):
        retention.compare(tmp_path, earlier)
    with pytest.raises(ValueError):
        retention.compare(tmp_path, "HEAD")
    file.chmod(0o755)
    with pytest.raises(ValueError):
        retention.compare(tmp_path, commit())
    file.chmod(0o644)
    file.write_text("other")
    changed = commit()
    with pytest.raises(ValueError):
        retention.compare(tmp_path, changed)
    monkeypatch.setattr(retention, "TEST_PATH", "role.py")
    monkeypatch.setattr(retention, "REVERSE_TEST", git("rev-parse", changed + ":role.py"))
    assert retention.compare(tmp_path, changed)["files"]["role.py"] == retention.REVERSE_TEST
    assert retention.compare(tmp_path, base)["files"] == retention.FILES
    file.unlink()
    with pytest.raises(ValueError):
        retention.compare(tmp_path, commit())
