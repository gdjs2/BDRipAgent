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
