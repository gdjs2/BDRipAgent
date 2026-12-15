"""Real pinned BDRip_Scripts release test; network disabled, upload responses stubbed."""

import hashlib
import json
import re
import subprocess
import tempfile
from pathlib import Path
from unittest.mock import patch

from bdrip.release import bbcode, screenshots
from bdrip.release.pipeline import source_description as upstream_source_description
from bdrip.release.torrent import verify_torrent
from PIL import Image
from torf import Torrent

from worker.adapters.release_runner import METADATA_SCHEMA, metadata_provider, run


def main():
    # Load the small formatting module without the application's language-label dependency.
    import runpy
    import sys
    from types import SimpleNamespace

    # Keep the documented renderer-venv entrypoint; ZIP helpers also need the
    # application's SQLAlchemy/settings dependencies from the same worker image.
    sys.path.append(f"/app/.venv/lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages")

    with patch.dict(sys.modules, langcodes=SimpleNamespace(Language=object)):
        formatter = runpy.run_path("/app/shared/naming.py")["source_description"]
    names = [
        "Movie.2026.1080p.Blu-ray.AVC.DTS-HD.MA.5.1@GROUP",
        "Movie.2026.2160p.UHD.Blu-ray.HEVC.TrueHD.7.1@GROUP",
        "1080p Blu-ray AVC DTS-HD MA 5.1-GROUP",
        "Disc.2.0-GROUP",
    ]
    for name in names:
        assert formatter(name) == upstream_source_description(Path(name))
    with tempfile.TemporaryDirectory(prefix="release-test-") as directory:
        root = Path(directory)
        movie = root / "SMOKE-TEST.Movie.2026.x264-WiKi.mkv"
        encoded = subprocess.run(
            [
                "ffmpeg",
                "-v",
                "info",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=size=320x180:rate=24:duration=1",
                "-f",
                "lavfi",
                "-i",
                "sine=frequency=440:duration=1",
                "-c:v",
                "libx264",
                "-c:a",
                "ac3",
                str(movie),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        original = movie.stat()
        encode_log = root / "encode.log"
        encode_log.write_text(encoded.stderr)
        pairs = []
        for index in range(2):
            pair = {"candidate_id": index + 1, "frame_number": index * 10 + 3}
            for kind in ("src", "encode"):
                image = root / f"{index}.{kind}.png"
                Image.new("RGB", (320, 180), (index * 80, 50, 100)).save(image)
                pair[kind] = str(image)
            pairs.append(pair)
        Image.new("RGB", (320, 180)).save(root / "not-selected.png")
        request = {
            "details": {
                "source": formatter(names[0]),
                "chinese_name": "测试电影",
                "extra_description": "双语中字",
                "tracker": "https://tracker.example/announce?passkey=fixture",
            },
            "title": "Movie",
            "year": 2026,
            "imdb_id": None,
            "smoke_test": True,
            "codec": "x264",
            "movie_path": str(movie),
            "package_dir": str(root / "package" / movie.stem),
            "pairs": pairs,
            "cache_dir": str(root / "cache"),
            "output_dir": str(root / "output"),
            "metadata_cache": str(root / "metadata.json"),
            "remote_suffix": "fixture",
        }
        request["imdb_id"] = "tt0000001"
        (root / "metadata.json").write_text(
            json.dumps(
                {
                    "schema_version": METADATA_SCHEMA,
                    "provider": metadata_provider(),
                    "imdb_id": "tt0000001",
                    "metadata": {
                        "name": "Movie",
                        "year": 2026,
                        "genre": "Drama",
                        "rating": "7.0/10 (100 votes)",
                        "imdb_url": "https://www.imdb.com/title/tt0000001/",
                        "release_date": "1999-03-31",
                        "plot": "Fixture plot",
                        "poster_url": "https://m.media-amazon.com/images/M/MV5Bdefault@._V1_.jpg",
                    },
                }
            )
        )
        calls = []
        interrupted = False

        def interrupted_upload(path, folder, token):
            nonlocal interrupted
            calls.append(path.name)
            if "000000003.1.encode" in path.name:
                raise RuntimeError("temporary fixture failure")
            if "000000013.0.src" in path.name and not interrupted:
                interrupted = True
                raise KeyboardInterrupt("fixture process interruption")
            return f"https://images.example/{path.name}", f"https://images.example/thumb-{path.name}"

        with (
            patch.object(screenshots, "upload_image", interrupted_upload),
            patch.object(screenshots.time, "sleep", lambda _: None),
        ):
            try:
                run(request, "fixture-token")
            except KeyboardInterrupt:
                pass
            else:
                raise AssertionError("Expected an interrupted upload")
        cache = json.loads((root / "cache/uploads.json").read_text())
        assert len(cache["screenshot_uploads"]["Comparison"]) == 1
        assert len(cache["failed_screenshot_uploads"]["Comparison"]) == 1
        assert not (root / "output/result.json").exists()
        calls.clear()

        def upload(path, folder, token):
            calls.append(path.name)
            assert folder.endswith("fixture/Comparison")
            return f"https://images.example/{path.name}", f"https://images.example/thumb-{path.name}"

        with patch.object(screenshots, "upload_image", upload):
            result = run(request, "fixture-token")
        assert len(calls) == 3, "Retry must upload failed AND previously unvisited images only"
        assert not any("000000003.0.src" in name for name in calls)
        assert result["uploaded_images"] == 4
        package = Path(request["package_dir"])
        expected = {movie.name, movie.stem + ".nfo", movie.stem + ".md5"}
        assert {p.name for p in package.iterdir()} == expected
        torrent_path = root / "output" / (movie.stem + ".torrent")
        torrent = Torrent.read(torrent_path)
        assert torrent.private and torrent.name == movie.stem
        assert {Path(str(p)).name for p in torrent.files} == expected
        assert verify_torrent(torrent_path, package)
        assert result["infohash"] == torrent.infohash
        assert result["md5"] == hashlib.md5(movie.read_bytes()).hexdigest()
        assert (package / (movie.stem + ".md5")).read_text().strip() == f"{result['md5']}  {movie.name}"
        assert (package / movie.name).stat().st_ino == original.st_ino
        assert (movie.stat().st_size, movie.stat().st_mtime_ns) == (original.st_size, original.st_mtime_ns)
        post = (root / "output" / (movie.stem + ".bbcode.txt")).read_text()
        default_poster = "https://m.media-amazon.com/images/M/MV5Bdefault@._V1_.jpg"
        assert re.search(r"\[img\]([^\[]+)\[/img\]", post)[1] == default_poster
        assert "测试电影" in post and "双语中字" in post and "SMOKE TEST" in post
        assert post.count("[URL=") == 4 and "not-selected" not in post
        assert post.index("000000003.0.src") < post.index("000000003.1.encode")
        nfo = (package / (movie.stem + ".nfo")).read_bytes().decode("cp437")
        assert "SMOKE TEST - Source reused" in nfo and request["details"]["source"] in nfo
        assert request["details"]["source"] in post
        assert "RELEASE DATE..............:[/font] 1999-03-31" in post
        assert "RELEASE DATE.........: 1999-03-31" in nfo
        assert result["movie_release_date"] == "1999-03-31"
        assert result["metadata_provider"] == metadata_provider()
        assert "Fixture plot" in post and "Drama" in post and "Drama" in nfo
        assert "7.0/10 (100 votes)" in post and "7.0/10 (100 votes)" in nfo
        assert "Movie.2026.1080p" not in nfo
        assert "320x180" in nfo
        with patch.object(
            screenshots, "upload_image", side_effect=AssertionError("Cached files must not upload again")
        ):
            run(request, "fixture-token")
        # Disabling uploads must ignore even successfully cached URLs and work
        # without a token, while retaining the upstream empty section heading.
        offline = {**request, "details": {**request["details"], "upload_screenshots": False}}
        offline["poster_url"] = "https://img9.doubanio.com/view/photo/l/public/p111.jpg"
        with patch.object(
            screenshots, "upload_screenshots_cached", side_effect=AssertionError("No uploads requested")
        ):
            offline_result = run(offline, "")
        offline_post = (root / "output" / (movie.stem + ".bbcode.txt")).read_text()
        assert ".Comparisons" in offline_post and "[URL=" not in offline_post
        assert "images.example" not in offline_post
        assert re.search(r"\[img\]([^\[]+)\[/img\]", offline_post)[1] == offline["poster_url"]
        assert default_poster not in offline_post
        assert offline_result["uploaded_images"] == 0 and offline_result["screenshots"] == []
        assert offline_result["upload_screenshots"] is False
        assert verify_torrent(torrent_path, package)
        reset = {**offline, "poster_url": ""}
        run(reset, "")
        reset_post = (root / "output" / (movie.stem + ".bbcode.txt")).read_text()
        assert re.search(r"\[img\]([^\[]+)\[/img\]", reset_post)[1] == default_poster
        assert offline["poster_url"] not in reset_post
        # The job's canonical IMDb cover snapshot must also override an older
        # renderer-cache cover so the system and exported header remain equal.
        canonical_cover = "https://m.media-amazon.com/images/M/MV5Bcanonical@._V1_.jpg"
        run({**offline, "poster_url": canonical_cover}, "")
        canonical_post = (root / "output" / (movie.stem + ".bbcode.txt")).read_text()
        assert re.search(r"\[img\]([^\[]+)\[/img\]", canonical_post)[1] == canonical_cover
        assert default_poster not in canonical_post
        normal_movie = root / "Movie.2026.x264-WiKi.mkv"
        normal_movie.hardlink_to(movie)
        normal_request = {
            **request,
            "smoke_test": False,
            "movie_path": str(normal_movie),
            "encoder_log": str(encode_log),
            "package_dir": str(root / "normal-package" / normal_movie.stem),
            "output_dir": str(root / "normal-output"),
            "cache_dir": str(root / "normal-cache"),
        }
        custom_description = (
            "[b]自定义电影介绍[/b]\nFirst paragraph.\n\nSecond paragraph with [i]formatting[/i]."
        )
        normal_request["details"] = {**normal_request["details"], "movie_description": custom_description}
        chosen_poster = "https://m.media-amazon.com/images/M/MV5B111@._V1_.jpg"
        normal_request["poster_url"] = chosen_poster
        with patch.object(screenshots, "upload_image", upload):
            normal_result = run(normal_request, "fixture-token")
        normal_post = (root / "normal-output" / f"{normal_movie.stem}.bbcode.txt").read_text()
        assert custom_description in normal_post
        assert normal_post.count(custom_description) == 1
        assert normal_post.count(f"[img]{chosen_poster}[/img]") == 1
        assert not normal_result["smoke_test"] and "frame I:" in normal_post
        assert "SMOKE TEST" not in normal_post and ".x264.Info" in normal_post
        # Check the actual BBCode first and styled middle heading lines:
        # a numeric title suffix and the release year are separate words, while
        # channel-layout decimals in the technical suffix remain intact.
        heading_cases = [
            (
                "Five Nights at Freddys 2",
                2025,
                "Five.Nights.at.Freddys.2.2025.1080p.BluRay.x264-WiKi",
                "Five Nights at Freddys 2 2025 1080p BluRay x264-WiKi",
            ),
            (
                "Movie",
                2026,
                "Movie.2026.1080p.BluRay.x264-WiKi",
                "Movie 2026 1080p BluRay x264-WiKi",
            ),
            (
                "The Running Man",
                2025,
                "The.Running.Man.2025.1080p.BluRay.x264-WiKi",
                "The Running Man 2025 1080p BluRay x264-WiKi",
            ),
            (
                "1917",
                2019,
                "1917.2019.1080p.BluRay.x264-WiKi",
                "1917 2019 1080p BluRay x264-WiKi",
            ),
            (
                "Class of 1999 2",
                1994,
                "Class.of.1999.2.1994.1080p.BluRay.x264.DTS-HD.MA.6.1-WiKi",
                "Class of 1999 2 1994 1080p BluRay x264 DTS-HD MA 6.1-WiKi",
            ),
            (
                "Movie 2",
                2026,
                "Movie.2.2026.1080p.BluRay.x264.DTS-HD.MA5.1-WiKi",
                "Movie 2 2026 1080p BluRay x264 DTS-HD MA 5.1-WiKi",
            ),
            (
                "Movie 2",
                2026,
                "Movie.2.2026.1080p.BluRay.x264.Atmos.TrueHD.5.1.2-WiKi",
                "Movie 2 2026 1080p BluRay x264 Atmos TrueHD 5.1.2-WiKi",
            ),
        ]
        original_heading, original_lookup = bbcode.release_heading, bbcode.imdb_metadata
        heading_cases += [
            (
                title,
                year,
                name.replace(f".{year}.", f".{year}.RERIP.", 1),
                heading.replace(f"{title} {year} ", f"{title} {year} RERIP ", 1),
            )
            for title, year, name, heading in list(heading_cases)
        ]
        for index, (title, year, release_name, expected_heading) in enumerate(heading_cases):
            heading_root = root / f"heading-{index}"
            heading_request = {
                **normal_request,
                "title": title,
                "year": year,
                "release_name": release_name,
                "details": {
                    **normal_request["details"],
                    "upload_screenshots": False,
                    "extra_description": "",
                },
                "package_dir": str(heading_root / release_name),
                "output_dir": str(heading_root / "output"),
                "cache_dir": str(heading_root / "cache"),
            }
            with patch.object(
                screenshots, "upload_screenshots_cached", side_effect=AssertionError("No uploads requested")
            ):
                heading_result = run(heading_request, "")
            assert bbcode.release_heading is original_heading
            assert bbcode.imdb_metadata is original_lookup
            heading_post = (heading_root / "output" / f"{release_name}.bbcode.txt").read_text()
            first_line = re.sub(r"\[[^\]]*\]", "", heading_post.splitlines()[0]).strip()
            assert first_line == expected_heading, (first_line, expected_heading)
            # Title/year are fixture fields: assert exact color boundaries, not
            # only the visible text, so year-like title numbers stay red too.
            suffix = expected_heading.removeprefix(f"{title} {year} ")
            expected_styled_heading = (
                f"[b][size=3][color=#ff0000]{title}[/color] {year} "
                + suffix.replace("BluRay", "[color=#054ed3]BluRay[/color]")
                + " [/size][/b]"
            )
            middle_headings = [line for line in heading_post.splitlines() if line.startswith("[b][size=3]")]
            assert middle_headings == [expected_styled_heading], (middle_headings, expected_styled_heading)
            assert (heading_root / release_name / f"{release_name}.mkv").stat().st_ino == original.st_ino
            assert verify_torrent(
                heading_root / "output" / f"{release_name}.torrent", heading_root / release_name
            )
            if ".RERIP." in release_name:
                import zipfile
                from uuid import uuid4

                from worker.pipeline.artifact_archives import build_archive
                from worker.pipeline.release_exports import publish, release_paths

                package = heading_root / release_name
                assert release_name in (package / f"{release_name}.nfo").read_text(encoding="cp437")
                checksum = (package / f"{release_name}.md5").read_text()
                assert (
                    f"{release_name}.mkv" in checksum
                    and hashlib.md5(movie.read_bytes()).hexdigest() in checksum
                )
                assert Torrent.read(heading_root / "output" / f"{release_name}.torrent").name == release_name
                ctx = SimpleNamespace(
                    check=lambda: None,
                    progress=lambda *args, **kwargs: None,
                    job=SimpleNamespace(id=str(uuid4()), release_name=release_name),
                    settings=SimpleNamespace(
                        workspace_root=root / "jobs", completed_root=root, artifacts_root=root / "artifacts"
                    ),
                )
                exported = publish(
                    ctx, [{**item, "storage": "completed"} for item in heading_result["artifacts"]]
                )
                bundle = release_paths(exported, ctx.settings.artifacts_root)["bundle_path"]
                assert bundle.endswith(" [ART] " + release_name)
                archive = Path(build_archive(ctx, bundle)["path"])
                assert archive.name == release_name + ".artifacts.zip"
                with zipfile.ZipFile(archive) as zipped:
                    assert zipped.testzip() is None
                    assert f"{bundle}/{release_name}/{release_name}.mkv" in zipped.namelist()
                    assert f"{bundle}/{release_name}.torrent" in zipped.namelist()
        # A template failure must not leave bridge overrides installed in the
        # upstream module for a subsequent generation in the same process.
        failed_root = root / "heading-render-failure"
        failed_request = {
            **heading_request,
            "package_dir": str(failed_root / release_name),
            "output_dir": str(failed_root / "output"),
            "cache_dir": str(failed_root / "cache"),
        }
        with patch.object(bbcode, "render", side_effect=RuntimeError("fixture renderer failure")):
            try:
                run(failed_request, "")
            except RuntimeError as error:
                assert str(error) == "fixture renderer failure"
            else:
                raise AssertionError("Expected the fixture renderer failure")
        assert bbcode.release_heading is original_heading
        assert bbcode.imdb_metadata is original_lookup
        # Date repair changes the NFO payload: repair its torrent pieces too.
        from worker.adapters.release_date_repair import dated_text, revised_torrent

        package = Path(normal_request["package_dir"])
        nfo_file = package / f"{normal_movie.stem}.nfo"
        torrent_file = Path(normal_request["output_dir"]) / f"{normal_movie.stem}.torrent"
        original_hash = Torrent.read(torrent_file).infohash
        original_video = normal_movie.read_bytes()
        updated_nfo = dated_text(nfo_file.read_bytes(), "1977-05-25")
        revised, pieces = revised_torrent(torrent_file, package, {nfo_file: updated_nfo})
        assert pieces and revised.infohash != original_hash
        nfo_file.write_bytes(updated_nfo)
        revised.write(torrent_file, overwrite=True)
        assert verify_torrent(torrent_file, package)
        assert normal_movie.read_bytes() == original_video
        assert b"1977-05-25" in dated_text(normal_post.encode(), "1977-05-25")
        # Exercise an NFO spanning several pieces and a boundary shared with video.
        multi = root / "multiple-pieces"
        multi.mkdir()
        (multi / "a.mkv").write_bytes(b"video" * 5000)
        large_nfo = multi / "b.nfo"
        large_nfo.write_bytes(b"RELEASE DATE.........: 1999-03-31\n" + b"." * 40000)
        multi_torrent = root / "multiple-pieces.torrent"
        generated = Torrent(path=multi, piece_size=16384)
        generated.generate()
        generated.write(multi_torrent)
        original_pieces = generated.metainfo["info"]["pieces"]
        changed = dated_text(large_nfo.read_bytes(), "1977-05-25")
        updated, affected = revised_torrent(multi_torrent, multi, {large_nfo: changed})
        assert len(affected) > 1 and 0 not in affected
        assert updated.metainfo["info"]["pieces"][:20] == original_pieces[:20]
        large_nfo.write_bytes(changed)
        updated.write(multi_torrent, overwrite=True)
        assert verify_torrent(multi_torrent, multi)
        # Restore for the remaining publication test.
        original_nfo = dated_text(updated_nfo, "1999-03-31")
        revised, _ = revised_torrent(torrent_file, package, {nfo_file: original_nfo})
        nfo_file.write_bytes(original_nfo)
        revised.write(torrent_file, overwrite=True)
        assert revised.infohash == original_hash

        from uuid import uuid4

        from worker.pipeline.release_exports import publish

        ctx = SimpleNamespace(
            check=lambda: None,
            progress=lambda *args, **kwargs: None,
            job=SimpleNamespace(id=str(uuid4()), release_name=normal_movie.stem),
            settings=SimpleNamespace(
                workspace_root=root / "jobs",
                completed_root=root,
                artifacts_root=root / "artifacts",
            ),
        )
        exported = publish(ctx, [{**item, "storage": "completed"} for item in normal_result["artifacts"]])
        public_torrent = next(Path(item["path"]) for item in exported if item["kind"] == "RELEASE_TORRENT")
        public_package = public_torrent.parent / normal_movie.stem
        assert public_torrent.parent.parent == root / "artifacts"
        assert " [ART] " in public_torrent.parent.name
        assert public_torrent.name == normal_movie.stem + ".torrent"
        assert verify_torrent(public_torrent, public_package)
        assert Torrent.read(public_torrent).name == public_package.name
        print(
            "PASS: real BDRip_Scripts BBCode/NFO/MD5/private torrent, piece verification, source-left pairs, resumable uploads, selected-only images, hard-linked media, and unchanged original MKV."
        )


if __name__ == "__main__":
    main()
