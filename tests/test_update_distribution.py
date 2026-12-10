from app.utils import updates
from scripts.release_manifest import source_files


def test_unconfigured_check_stays_offline(monkeypatch):
    monkeypatch.setattr(updates, "MANIFEST_URL", "")
    calls = []
    monkeypatch.setattr(updates.requests, "get", lambda *a, **kw: calls.append(a))
    result = updates.check_for_update()
    assert result.status == "error"
    assert "no update service" in result.error
    assert not calls


def test_configured_check_validates_download_host(monkeypatch):
    monkeypatch.setattr(updates, "TRUSTED_HOSTS", ("downloads.example.invalid",))
    manifest = {"version": "2.0.0", "url": "https://downloads.example.invalid/bmo/"}
    monkeypatch.setattr(updates, "fetch_manifest", lambda: manifest)
    assert updates.check_for_update("1.0.0").status == "update"
    manifest["url"] = "https://downloads.example.invalid.untrusted.invalid/bmo/"
    assert updates.check_for_update("1.0.0").status == "error"


def test_source_archive_omits_local_files(tmp_path):
    public = {"app/utils/updates.py", "README.md", "licenses/pkg/LICENSE"}
    private = {"app/utils/_updates_local.py", "BMO_REVIEW.md", "notes.txt",
               "scripts/key.pem", "installer/setup.exe", "validation/results.json"}
    for name in public | private:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert {p.relative_to(tmp_path).as_posix() for p in source_files(tmp_path)} == public
