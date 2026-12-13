import os

import pytest

from shared.db import session
from shared.models import MovieJob


def entry(client, path="", name=None):
    response = client.get("/api/incoming", params={"path": path})
    assert response.status_code == 200, response.text
    return next(e for e in response.json()["entries"] if e["name"] == name)


def delete(client, item):
    return client.request(
        "DELETE",
        "/api/incoming/files",
        json={
            "path": item["path"],
            "confirm": item["path"],
            "version": item["version"],
        },
    )


def test_incoming_browses_and_deletes_only_confirmed_unused_files(client, environment):
    folder = environment.source_root / "Nested folder"
    folder.mkdir()
    source = folder / "Movie.mkv"
    source.write_bytes(b"unused incoming source")
    assert entry(client, name="Nested folder")["kind"] == "directory"
    item = entry(client, "Nested folder", "Movie.mkv")
    assert item["can_delete"] and item["size"] == source.stat().st_size
    wrong = client.request("DELETE", "/api/incoming/files", json={**item, "confirm": "wrong"})
    assert wrong.status_code == 422  # Extra listing fields are not accepted as mutation input.
    wrong = client.request(
        "DELETE",
        "/api/incoming/files",
        json={"path": item["path"], "version": item["version"], "confirm": "wrong"},
    )
    assert wrong.status_code == 409 and source.exists()
    assert delete(client, item).status_code == 200
    assert not source.exists() and folder.is_dir()
    assert delete(client, item).status_code == 404


def test_incoming_protects_completed_jobs_and_rechecks_usage(client, new_job, environment):
    item = entry(client, name="Movie.mkv")
    assert not item["can_delete"] and item["jobs"][0]["id"] == new_job["id"]
    with session() as db:
        db.get(MovieJob, new_job["id"]).state = "COMPLETE"
        db.commit()
    assert delete(client, item).status_code == 409
    assert (environment.source_root / "Movie.mkv").exists()
    # A client seeing an unused file cannot bypass a job created after its listing.
    other = environment.source_root / "Other.mkv"
    other.write_bytes(b"source")
    free = entry(client, name="Other.mkv")
    assert free["can_delete"]
    assert (
        client.post(
            "/api/jobs", json={"source_path": "Other.mkv", "title": "Other", "year": 2026}
        ).status_code
        == 201
    )
    assert delete(client, free).status_code == 409


def test_incoming_rejects_changed_files_traversal_and_symlinks(client, environment, tmp_path):
    source = environment.source_root / "Movie.mkv"
    source.write_bytes(b"first")
    item = entry(client, name="Movie.mkv")
    source.write_bytes(b"replaced source")
    assert delete(client, item).status_code == 409
    external = tmp_path / "outside.mkv"
    external.write_bytes(b"preserve")
    (environment.source_root / "link.mkv").symlink_to(external)
    (environment.source_root / "inside-link.mkv").symlink_to(source)
    (environment.source_root / "folder-link").symlink_to(tmp_path)
    for name in ("link.mkv", "inside-link.mkv"):
        link = entry(client, name=name)
        assert not link["can_delete"]
        assert delete(client, link).status_code == 409
    for path in ("../", "/tmp", "folder-link"):
        assert client.get("/api/incoming", params={"path": path}).status_code == 409
    bad = {**item, "path": "../outside.mkv"}
    assert delete(client, bad).status_code == 409
    assert external.read_bytes() == b"preserve"
    assert source.read_bytes() == b"replaced source"
    client.headers.clear()
    assert client.get("/api/incoming").status_code == 401
    assert delete(client, item).status_code == 401


@pytest.mark.parametrize("when", ["before_delete", "during_capture"])
def test_incoming_rejects_timestamp_preserving_in_place_rewrite(client, environment, monkeypatch, when):
    source = environment.source_root / "Movie.mkv"
    source.write_bytes(b"confirmed")
    original = source.stat()
    confirmed = entry(client, name=source.name)

    def replace_bytes():
        source.write_bytes(b"different")
        os.utime(source, ns=(original.st_atime_ns, original.st_mtime_ns))
        assert os.path.samestat(source.stat(), original)

    if when == "before_delete":
        replace_bytes()
    else:
        rename = os.rename

        def race(*args, **kwargs):
            replace_bytes()
            return rename(*args, **kwargs)

        monkeypatch.setattr(os, "rename", race)
    assert delete(client, confirmed).status_code == 409
    assert source.read_bytes() == b"different"
    assert list(environment.source_root.iterdir()) == [source]


@pytest.mark.parametrize("match", [True, False], ids=["confirmed-capture", "changed-capture"])
def test_capture_keeps_new_arrival_at_public_name(client, environment, monkeypatch, match):
    root = environment.source_root
    public = root / "Movie.mkv"
    public.write_bytes(b"confirmed")
    confirmed = entry(client, name=public.name)
    rename = os.rename

    def race(*args, **kwargs):
        if not match:
            different = root / "incoming.tmp"
            different.write_bytes(b"unconfirmed")
            different.replace(public)
        rename(*args, **kwargs)
        public.write_bytes(b"new arrival")

    monkeypatch.setattr(os, "rename", race)
    result = delete(client, confirmed)
    assert result.status_code == (200 if match else 409)
    assert public.read_bytes() == b"new arrival"
    if match:
        assert list(root.iterdir()) == [public]
    else:
        (recovery,) = root.glob(".incoming-delete-*.partial")
        captured = recovery / public.name
        assert captured.read_bytes() == b"unconfirmed"
        assert str(captured.relative_to(root)) in result.text
        assert client.get("/api/incoming", params={"path": recovery.name}).status_code == 409
        assert all(
            item["path"] != str(captured.relative_to(root)) for item in client.get("/api/sources").json()
        )
    assert [item["name"] for item in client.get("/api/incoming").json()["entries"]] == [public.name]


@pytest.mark.parametrize("kind", ["symlink", "directory"])
def test_capture_preserves_replacement_type_and_contents(client, environment, tmp_path, monkeypatch, kind):
    target = tmp_path / "untouched.mkv"
    target.write_bytes(b"untouched")
    source = environment.source_root / "Movie.mkv"
    source.write_bytes(b"confirmed")
    confirmed = entry(client, name=source.name)
    rename = os.rename

    def race(*args, **kwargs):
        source.unlink()
        if kind == "symlink":
            source.symlink_to(target)
        else:
            source.mkdir()
            (source / "keep.txt").write_text("preserved")
        return rename(*args, **kwargs)

    monkeypatch.setattr(os, "rename", race)
    assert delete(client, confirmed).status_code == 409
    assert list(environment.source_root.iterdir()) == [source]
    if kind == "symlink":
        assert source.is_symlink() and source.readlink() == target
    else:
        assert (source / "keep.txt").read_text() == "preserved"
    assert target.read_bytes() == b"untouched"


def test_read_failure_after_capture_reports_recoverable_bytes(client, environment, monkeypatch):
    import hashlib

    root = environment.source_root
    source = root / "Movie.mkv"
    source.write_bytes(b"confirmed")
    confirmed = entry(client, name=source.name)
    digest = hashlib.file_digest

    def read_failure(*args, **kwargs):
        if not source.exists():
            raise OSError("injected second read failure")
        return digest(*args, **kwargs)

    monkeypatch.setattr(hashlib, "file_digest", read_failure)
    result = delete(client, confirmed)
    assert result.status_code == 409
    (captured,) = root.glob(".incoming-delete-*.partial/Movie.mkv")
    assert str(captured.relative_to(root)) in result.text
    assert captured.read_bytes() == b"confirmed"
