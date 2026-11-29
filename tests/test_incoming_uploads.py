import asyncio
import subprocess

import pytest
from starlette.requests import ClientDisconnect

from backend.app.incoming_uploads import receive_upload


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "sample.mkv"
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=size=32x24:rate=1:duration=2",
            "-c:v",
            "ffv1",
            str(path),
        ],
        check=True,
    )
    return path.read_bytes()


def upload(client, data, filename="Uploaded.mkv", path=""):
    return client.post(
        "/api/incoming/upload",
        params={"filename": filename, "path": path},
        content=data,
        headers={"Content-Type": "application/octet-stream"},
    )


def test_video_upload_nested_directory_source_listing_and_no_overwrite(client, environment, video):
    (environment.source_root / "Movies").mkdir()
    response = upload(client, video, "新 Movie.MKV", "Movies")
    assert response.status_code == 201, response.text
    assert response.json()["size"] == len(video)
    path = environment.source_root / "Movies/新 Movie.MKV"
    assert path.read_bytes() == video
    sources = client.get("/api/sources").json()
    assert any(item["path"] == "Movies/新 Movie.MKV" for item in sources)
    assert upload(client, b"other", "新 Movie.MKV", "Movies").status_code == 409
    assert path.read_bytes() == video
    assert not list(environment.source_root.rglob(".incoming-upload-*"))
    client.headers.clear()
    assert upload(client, video).status_code == 401


@pytest.mark.parametrize(
    "filename,path,data",
    [
        ("../escape.mkv", "", b"bad"),
        ("bad.mp4", "", b"bad"),
        (".hidden.mkv", "", b"bad"),
        ("empty.mkv", "", b""),
        ("fake.mkv", "", b"not a video"),
        ("Bad.mkv", "../", b"bad"),
    ],
)
def test_bad_uploads_leave_no_partial_source(client, environment, filename, path, data):
    response = upload(client, data, filename, path)
    assert response.status_code == 409, response.text
    assert not list(environment.source_root.rglob("*"))


def test_partial_files_are_hidden_and_disconnects_clean_up(client, environment, video):
    class Request:
        headers = {}

        async def stream(self):
            yield video[:50]
            assert not client.get("/api/incoming").json()["entries"]
            assert not client.get("/api/sources").json()
            raise ClientDisconnect()

    with pytest.raises(ClientDisconnect):
        asyncio.run(receive_upload(Request(), "", "Interrupted.mkv"))
    assert not list(environment.source_root.iterdir())


def test_stream_limit_races_and_symlink_directories(client, environment, tmp_path, video):
    environment.incoming_upload_max_bytes = 10
    assert upload(client, video).status_code == 413

    class Request:
        headers = {}

        async def stream(self):
            yield video[:8]
            yield video[8:16]

    with pytest.raises(Exception) as error:
        asyncio.run(receive_upload(Request(), "", "Chunked.mkv"))
    assert error.value.status_code == 413
    environment.incoming_upload_max_bytes = 256 * 1024**3
    (environment.source_root / "link").symlink_to(tmp_path)
    assert upload(client, video, path="link").status_code == 409

    class Concurrent:
        headers = {}

        async def stream(self):
            yield video
            (environment.source_root / "Race.mkv").write_bytes(b"other writer")

    with pytest.raises(ValueError, match="already exists"):
        asyncio.run(receive_upload(Concurrent(), "", "Race.mkv"))
    assert (environment.source_root / "Race.mkv").read_bytes() == b"other writer"
    assert not list(environment.source_root.glob(".incoming-upload-*"))


def test_missing_source_still_reserved_by_retained_job(client, new_job, environment, video):
    (environment.source_root / "Movie.mkv").unlink()
    assert upload(client, video, "Movie.mkv").status_code == 409
    assert not (environment.source_root / "Movie.mkv").exists()
