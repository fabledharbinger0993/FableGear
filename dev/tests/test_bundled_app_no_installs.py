"""A self-contained FableGear.app (sys.frozen) installs, upgrades and downloads nothing:
no git, no Homebrew, no launcher build. Its version comes from the VERSION file in the bundle."""
import subprocess
import sys

import pytest

import helpers
import update_checker as uc


def _no_subprocess(*a, **k):
    raise AssertionError(f"a bundled app must not run {a[0] if a else k}")


def test_bundled_update_check_reads_version_without_git(tmp_path, monkeypatch):
    (tmp_path / "VERSION").write_text("v1.3.0+gabc1234\n")
    monkeypatch.setattr(uc, "__file__", str(tmp_path / "update_checker.py"))
    monkeypatch.setattr(uc, "_BUNDLED", True)
    monkeypatch.setattr(uc.subprocess, "run", _no_subprocess)
    assert uc._local_version() == ("v1.3.0+gabc1234", False)


def test_bundled_check_now_never_fetches_with_git(tmp_path, monkeypatch):
    monkeypatch.setattr(uc, "__file__", str(tmp_path / "update_checker.py"))
    monkeypatch.setattr(uc, "_BUNDLED", True)
    monkeypatch.setattr(uc.subprocess, "run", _no_subprocess)
    monkeypatch.setattr(uc, "_fetch_latest_release", lambda: {"tag_name": "v9.9.9", "html_url": ""})
    uc.check_now()


def test_bundled_release_info_comes_from_the_version_file(tmp_path, monkeypatch):
    (tmp_path / "VERSION").write_text("v1.3.0+gabc1234\n")
    monkeypatch.delenv("FABLEGEAR_VERSION", raising=False)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(helpers, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(helpers.subprocess, "check_output", _no_subprocess)
    info = helpers._release_info()
    assert info["label"] == "Version: v1.3.0+gabc1234"
    assert info["source"] == "bundle"


@pytest.fixture()
def bundled_client(monkeypatch):
    import app as app_module
    monkeypatch.setattr(app_module, "_BUNDLED_APP", True)
    monkeypatch.setattr(app_module.subprocess, "run", _no_subprocess)
    monkeypatch.setattr(app_module.subprocess, "Popen", _no_subprocess)
    app_module.app.config["TESTING"] = True
    return app_module, app_module.app.test_client()


def test_bundled_app_refuses_brew_upgrade(bundled_client):
    _, client = bundled_client
    assert client.get("/api/run/brew-upgrade").status_code == 400


def test_bundled_app_does_not_check_homebrew(bundled_client, monkeypatch):
    app_module, client = bundled_client
    monkeypatch.setattr(app_module, "_brew_check_now", _no_subprocess)
    assert client.post("/api/brew/check").status_code == 200


def test_bundled_app_builds_no_launcher(bundled_client, monkeypatch, tmp_path):
    app_module, client = bundled_client
    exe = tmp_path / "FableGear.app" / "Contents" / "MacOS" / "FableGear"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    monkeypatch.setattr(sys, "executable", str(exe))
    pinned = []
    monkeypatch.setattr(app_module, "_pin_to_dock", pinned.append)
    resp = client.post("/api/onboarding/install-app", json={"dock": True})
    assert resp.status_code == 200
    assert resp.get_json()["path"] == str((tmp_path / "FableGear.app").resolve())
    assert pinned == [str((tmp_path / "FableGear.app").resolve())]


def test_subprocess_is_untouched_outside_these_tests():
    assert subprocess.run is not _no_subprocess
