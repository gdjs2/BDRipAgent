"""Bridge executed by BDRip_Scripts' pinned Python, without importing the app.

Reuse its upload cache, templates, MediaInfo formatting, MD5 and torrent verifier.
Paths and inputs are prepared by the trusted worker; no shell commands are used.
"""

import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import UTC, date, datetime
from importlib.metadata import version
from pathlib import Path
from urllib.parse import quote, quote_plus, urlparse

METADATA_SCHEMA = 2
METADATA_FIELDS = ("name", "genre", "rating", "imdb_url", "release_date", "plot", "poster_url")


def metadata_provider():
    return f"imdbinfo {version('imdbinfo')}"


def release_poster(selected, default):
    # This bridge runs in the pinned renderer environment, outside the app package.
    if isinstance(selected, str) and not re.search(r"[\s\[\]\x00-\x1f]", selected):
        try:
            url = urlparse(selected)
            if (
                url.scheme == "https"
                and (
                    url.hostname in {"m.media-amazon.com", "ia.media-amazon.com", "image.tmdb.org"}
                    or re.fullmatch(r"img\d+\.doubanio\.com", url.hostname or "")
                )
                and not (url.username or url.password or url.port or url.fragment)
            ):
                return selected
        except ValueError:
            pass
    return default


def checked_metadata(record, imdb_id, provider):
    if (
        not isinstance(record, dict)
        or record.get("schema_version") != METADATA_SCHEMA
        or record.get("imdb_id") != imdb_id
        or record.get("provider") != provider
    ):
        raise ValueError("IMDb metadata cache identity/version changed")
    info = record.get("metadata")
    if not isinstance(info, dict) or any(not isinstance(info.get(field), str) for field in METADATA_FIELDS):
        raise ValueError("IMDb returned incomplete release metadata")
    if not info["name"].strip() or type(info.get("year")) is not int:
        raise ValueError("IMDb returned no usable title/year")
    url = urlparse(info["imdb_url"])
    if (
        url.scheme not in ("http", "https")
        or url.hostname not in ("imdb.com", "www.imdb.com", "m.imdb.com")
        or url.path.rstrip("/") != f"/title/{imdb_id}"
    ):
        raise ValueError("IMDb returned release metadata for a different title")
    return dict(info)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


class Progress:
    def __init__(self, path):
        self.path, self.phase = path, None
        self.last_bytes_report = 0.0

    def report(self, percentage, phase, **detail):
        write_json(self.path, {"percentage": percentage, "phase": phase, **detail})
        if phase != self.phase:
            print(f"Release: {phase}", flush=True)
            self.phase = phase

    def bytes(self, completed, total, start, span, phase):
        now = time.monotonic()
        if completed in (0, total) or now - self.last_bytes_report >= 0.5:
            self.report(
                start + span * completed / max(1, total), phase, completed_bytes=completed, total_bytes=total
            )
            self.last_bytes_report = now

    def update(self, renderable):
        # BDRip_Scripts' torrent helper reports verified piece counts as Rich Text.
        text = renderable.plain
        verifying = "verifying torrent" in text
        match = re.search(r"\((\d+)/(\d+)\)", text)
        current, total = map(int, match.groups()) if match else (0, 0)
        start, span = (80, 20) if verifying else (60, 20)
        self.report(
            start + span * current / max(1, total),
            "Verifying torrent pieces" if verifying else "Hashing torrent pieces",
            completed_pieces=current,
            total_pieces=total,
        )


def metadata(request, progress):
    cache = Path(request["metadata_cache"])
    imdb_id = request.get("imdb_id")
    provider = metadata_provider()
    if request.get("metadata_provider", provider) != provider:
        raise RuntimeError("The application and release IMDb clients differ; update the worker image")
    if imdb_id and cache.is_file():
        try:
            saved = json.loads(cache.read_text())
            return checked_metadata(saved, imdb_id, provider), []
        except (ValueError, KeyError, OSError):
            pass
    if imdb_id:
        progress.report(10, "Reading IMDb release metadata", indeterminate=True)
        try:
            response = subprocess.run(
                [sys.executable, "-I", str(Path(__file__).resolve()), "--metadata", imdb_id],
                capture_output=True,
                text=True,
                timeout=request.get("metadata_timeout", 25),
                check=True,
                env={
                    key: value
                    for key, value in os.environ.items()
                    if key
                    in (
                        "PATH",
                        "LANG",
                        "SSL_CERT_FILE",
                        "SSL_CERT_DIR",
                        "REQUESTS_CA_BUNDLE",
                        "HTTP_PROXY",
                        "HTTPS_PROXY",
                        "NO_PROXY",
                        "http_proxy",
                        "https_proxy",
                        "no_proxy",
                    )
                },
            )
            record = json.loads(response.stdout)
            value = checked_metadata(record, imdb_id, provider)
            write_json(cache, record)
            return value, []
        except (subprocess.SubprocessError, ValueError):
            raise RuntimeError(
                "IMDb release metadata unavailable or invalid. Retry release generation; "
                "BBCode and NFO were not generated with placeholder movie details."
            ) from None
    else:
        warning = "No IMDb ID on this job; saved title/year used, other movie details marked Unknown."
    return {
        "name": request["title"],
        "year": request["year"],
        "genre": "Unknown",
        "rating": "N/A",
        "imdb_url": f"https://www.imdb.com/title/{imdb_id}/" if imdb_id else "Unknown",
        "release_date": "Unknown",
        "plot": "",
        "poster_url": "",
    }, [warning]


def movie_release_date(request, info):
    """Prefer a verified movie date; never substitute the packaging day."""
    record = {}
    cache = request.get("release_date_cache")
    if cache and Path(cache).is_file():
        try:
            saved = json.loads(Path(cache).read_text())
            if isinstance(saved, dict) and saved.get("imdb_id") == request.get("imdb_id"):
                record = saved
        except (ValueError, OSError):
            pass
    for value, source in (
        (record.get("release_date"), record.get("source_url") or info.get("imdb_url")),
        (info.get("release_date"), info.get("imdb_url")),
    ):
        try:
            if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
                raise ValueError("Missing full release date")
            return date.fromisoformat(value).isoformat(), source
        except ValueError:
            pass
    return "Unknown", None


def display_release_name(name):
    """Separate title/year tokens while retaining technical audio channel decimals."""
    prefix = ""
    if boundary := re.search(r"\.\d{4}\.(?:RERIP\.)?(?=\d{3,4}[pi]\b)", name, flags=re.IGNORECASE):
        prefix, name = name[: boundary.end()].replace(".", " "), name[boundary.end() :]
    name = re.sub(r"\b(DTS(?:-HD)?\.MA)(?=\d+\.\d+\b)", r"\1.", name, flags=re.IGNORECASE)
    return prefix + "".join(
        part if index % 2 else part.replace(".", " ")
        for index, part in enumerate(re.split(r"(\b\d+(?:\.\d+)+\b)", name))
    )


def release_heading(english_name):
    """Keep title and release-detail colors separate, even for year-like titles."""
    name = english_name.strip()
    match = re.match(r"^(.*?)(\s+\d{4}\s+(?:RERIP\s+)?\d{3,4}[pi]\b.*)$", name, flags=re.IGNORECASE)
    if not match:
        # Older/manual release names may not contain a resolution token.
        match = re.match(r"^(.*?)(\s+\d{4}\b.*)$", name)
    movie_title, details = match.groups() if match else (name, "")
    details = re.sub(r"\bBluRay\b", "[color=#054ed3]BluRay[/color]", details, flags=re.IGNORECASE)
    return f"[b][size=3][color=#ff0000]{movie_title}[/color]{details} [/size][/b]"


def uhd_encoder_summary(path, expected_frames):
    """x265 summaries vary by preset; require complete actual frame statistics."""
    lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    patterns = [
        r"Main .* profile, Level-",
        r"frame I:",
        r"frame P:",
        r"frame B:",
        r"Weighted P-Frames:",
        r"Weighted B-Frames:",
        r"consecutive B-frames:",
    ]
    selected = []
    for pattern in patterns:
        found = [
            match.group(0).strip()
            for line in lines
            if (match := re.search(r"x265 \[info\]: " + pattern + r".*", line))
        ]
        selected.append(found[-1] if found else None)
    frame_counts = [
        int(match[1]) for line in selected if line and (match := re.search(r"frame [IPB]:\s*(\d+)", line))
    ]
    if (
        not selected[0]
        or not frame_counts
        or type(expected_frames) is not int
        or sum(frame_counts) != expected_frames
    ):
        raise ValueError("The UHD x265 summary does not account for all validated encoded frames")
    return "\n".join(line for line in selected if line)


def run(request, token):
    from bdrip.release import bbcode, media, nfo, screenshots
    from bdrip.release.pipeline import extract_encoder_info
    from bdrip.release.torrent import create_private_torrent

    details = request["details"]
    source = details.get("source", "")
    if not isinstance(source, str) or not source.strip() or any(ord(c) < 32 or ord(c) == 127 for c in source):
        raise ValueError("Enter a single-line Source in the Release form before generating files")
    source = source.strip()
    upload_enabled = details.get("upload_screenshots", True)
    if upload_enabled and not token.strip():
        raise ValueError("TU_TTG_TOKEN is required for screenshot uploads")
    output = Path(request["output_dir"])
    output.mkdir(parents=True, exist_ok=True)
    progress = Progress(output / "progress.json")
    progress.report(0, "Preparing release")
    movie = Path(request["movie_path"])
    original = movie.stat()
    package = Path(request["package_dir"])
    package.mkdir(parents=True, exist_ok=True)
    release_name = request.get("release_name", movie.stem)
    distribution_movie = package / f"{release_name}.mkv"
    if not distribution_movie.exists():
        # Both paths live under COMPLETED_ROOT; large movies need no second copy.
        try:
            os.link(movie, distribution_movie)
        except OSError:
            copied = 0
            progress.bytes(0, original.st_size, 0, 10, "Copying release media")
            temporary = distribution_movie.with_suffix(".partial")
            try:
                with movie.open("rb") as incoming, temporary.open("wb") as outgoing:
                    while block := incoming.read(8 * 1024 * 1024):
                        outgoing.write(block)
                        copied += len(block)
                        progress.bytes(copied, original.st_size, 0, 10, "Copying release media")
                temporary.replace(distribution_movie)
            finally:
                temporary.unlink(missing_ok=True)
    info, warnings = metadata(request, progress)
    info["name"], info["year"] = request["title"], request["year"]
    info["release_date"], date_source = movie_release_date(request, info)
    if info["release_date"] == "Unknown":
        warnings.append("Movie release date unavailable; RELEASE DATE is marked Unknown.")
    for warning in warnings:
        print(warning, flush=True)
    progress.report(12, "Reading final media information", indeterminate=True)
    technical = media.media_metadata(distribution_movie)
    smoke = request.get("smoke_test", False)
    encoder = "SMOKE TEST - Source reused" if smoke else "WiKi"
    if smoke:
        encoder_info = (
            "SMOKE TEST: video encoding and encode validation were skipped. Source video was reused."
        )
    elif request.get("encoder_log"):
        encoder_info = (
            uhd_encoder_summary(request["encoder_log"], request.get("validated_frames"))
            if request.get("workflow") == "uhd"
            else extract_encoder_info(Path(request["encoder_log"]), request["codec"])
        )
    else:
        raise ValueError("The successful encoding task log is required for the release summary")
    encoder_path = output / "encoder-info.txt"
    encoder_path.write_text(encoder_info + "\n", encoding="utf-8")
    description = "\n".join(
        [
            f"◎译　　名　{details['chinese_name']}",
            f"◎片　　名　{info['name']}",
            f"◎年　　代　{info['year']}",
            f"◎类　　别　{info['genre']}",
            f"◎IMDb评分　{info['rating']}",
            f"◎IMDb链接　{info['imdb_url']}",
            "",
            "◎简　　介",
            "",
            info["plot"] or "暂无简介",
        ]
    )
    cache_dir = Path(request["cache_dir"])
    comparison = cache_dir / "Screenshots/Comparison"
    comparison.mkdir(parents=True, exist_ok=True)
    for pair in request["pairs"]:
        for index, kind in enumerate(("src", "encode")):
            # The upstream renderer sorts naturally: explicit 0/1 keeps Source on the left.
            name = f"{pair['frame_number']:09d}.{index}.{kind}.png"
            if smoke:
                name = "SMOKE-TEST." + name
            target = comparison / name
            if not target.exists():
                shutil.copyfile(pair[kind], target)
    total = len(request["pairs"]) * 2
    # A nonempty section map with empty contents keeps the upstream comparison
    # heading but suppresses every image, including URLs cached by earlier runs.
    uploaded = {"Comparison": {}, "More": {}}
    if upload_enabled:
        cache_path = cache_dir / "uploads.json"
        uploads = json.loads(cache_path.read_text()) if cache_path.is_file() else {}
        # Retry every missing image, including unvisited images after an interruption.
        uploads.pop("failed_screenshot_uploads", None)
        cached = screenshots.cached_screenshot_urls(uploads, comparison.parent)
        done = len(cached.get("Comparison", {}))
        progress.report(
            15 + 20 * done / total, "Uploading selected screenshot pairs", uploaded=done, total_images=total
        )

        def upload_event(event, path, attempt, attempts, error):
            nonlocal done
            if event == "success":
                done += 1
            progress.report(
                15 + 20 * done / total,
                "Uploading selected screenshot pairs",
                uploaded=done,
                total_images=total,
                image=path.name,
                attempt=attempt,
            )
            print(f"Screenshot {path.name}: {event} (attempt {attempt}/{attempts})", flush=True)

        uploaded, failures = screenshots.upload_screenshots_cached(
            uploads,
            cache_path,
            comparison.parent,
            f"{screenshots.remote_release_folder(movie)}/{request['remote_suffix']}",
            token,
            event_callback=upload_event,
            verbose=False,
        )
        if failures or len(uploaded.get("Comparison", {})) != total:
            raise RuntimeError(
                "Some screenshot uploads failed. Retry this stage to resume the missing images."
            )
    quality_section = ""
    quality = request.get("video_quality")
    if quality and not smoke:
        vmaf, xpsnr = quality["vmaf"], quality["xpsnr"]
        quality_lines = [
            ("VMAF (mean)", f"{vmaf['mean']:.2f}"),
            ("VMAF (5th percentile)", f"{vmaf['p5']:.2f}"),
            ("XPSNR", f"{float(xpsnr['minimum']):.2f} dB"),
            (
                "XPSNR (Y / U / V)",
                " / ".join(f"{float(xpsnr['channels'][c]):.2f}" for c in ("y", "u", "v")) + " dB",
            ),
        ]
        quality_section = "[u][b].Quality.Info[/b][/u]\n" + "\n".join(
            bbcode.info_line(label, value) for label, value in quality_lines
        )
    config = {
        "file_path": str(distribution_movie),
        "screenshots_dir": str(comparison.parent),
        "imdb_id": request.get("imdb_id") or "unavailable",
        "movie_name": request["title"],
        "english_name": display_release_name(release_name),
        **details,
        "poster_url": release_poster(request.get("poster_url"), info["poster_url"]),
        "encoder": encoder,
        "source": source,
        "encoder_info": encoder_info,
        "movie_description": details.get("movie_description", "").strip() or description,
        "release_date": info["release_date"],
    }
    progress.report(35, "Generating BBCode and NFO", indeterminate=True)
    # render() otherwise always refetches IMDb, even with complete overrides. This
    # isolated process supplies the one bounded/cached lookup to the upstream template.
    lookup, heading = bbcode.imdb_metadata, bbcode.release_heading
    try:
        bbcode.imdb_metadata = lambda _: dict(info)
        bbcode.release_heading = release_heading
        post = bbcode.render(config, output, uploaded)
    finally:
        bbcode.imdb_metadata = lookup
        bbcode.release_heading = heading
    if quality_section:
        encoder_heading = bbcode.encoder_info_heading(technical["video_codec"])
        encoder_section = f"[b][u]{encoder_heading}[/u][/b]\n{encoder_info.strip()}\n[/quote]"
        if post.count(encoder_section) != 1:
            raise ValueError("Could not locate the encoder section for video quality information")
        post = post.replace(encoder_section, quality_section + "\n\n" + encoder_section, 1)
    bbcode_path = output / f"{release_name}.bbcode.txt"
    bbcode_path.write_text(post.replace("[img][/img]\n\n", ""), encoding="utf-8")
    nfo_metadata = {
        **technical,
        **info,
        "file_name": release_name,
        "encoded_by": encoder,
        "imdb": info["imdb_url"],
        "source": source,
        "release_date": info["release_date"],
        "hdr_format": request.get("hdr_format"),
        "language": technical["languages"],
        "framerate": technical["frame_rate"],
        "resolution": f"{technical['resolution']} ({technical['aspect_ratio']})",
    }
    nfo_path = package / f"{release_name}.nfo"
    nfo_path.write_bytes(nfo.render_nfo(nfo_metadata, "cp437"))
    hashed = 0
    digest = hashlib.md5()
    progress.bytes(0, original.st_size, 40, 20, "Calculating movie MD5")
    with distribution_movie.open("rb") as stream:
        while block := stream.read(8 * 1024 * 1024):
            digest.update(block)
            hashed += len(block)
            progress.bytes(hashed, original.st_size, 40, 20, "Calculating movie MD5")
    checksum = digest.hexdigest()
    md5_path = package / f"{release_name}.md5"
    md5_path.write_text(f"{checksum}  {distribution_movie.name}\n", encoding="ascii")
    progress.report(60, "Hashing torrent pieces")
    torrent_path = output / f"{release_name}.torrent"
    infohash = create_private_torrent(
        {"torrent": {"tracker": details["tracker"], "verify": True}},
        package,
        torrent_path,
        status=progress,
    )
    current = movie.stat()
    if (original.st_size, original.st_mtime_ns) != (current.st_size, current.st_mtime_ns):
        raise RuntimeError("Final media changed while generating the release")
    result = {
        "infohash": infohash,
        "movie_release_date": info["release_date"],
        "movie_release_date_source": date_source,
        "metadata_provider": metadata_provider(),
        "md5": checksum,
        "uploaded_images": total if upload_enabled else 0,
        "upload_screenshots": upload_enabled,
        "upload_host": "TTG",
        "smoke_test": smoke,
        "warnings": warnings,
        "screenshots": [
            {"filename": p.name, "url": full, "thumbnail_url": thumb}
            for p, (full, thumb) in sorted(uploaded.get("Comparison", {}).items())
        ],
        "artifacts": [
            {"path": str(path), "kind": kind, "storage": storage}
            for path, kind, storage in [
                (bbcode_path, "RELEASE_BBCODE", "workspace"),
                (torrent_path, "RELEASE_TORRENT", "workspace"),
                (encoder_path, "RELEASE_ENCODER_INFO", "workspace"),
                (nfo_path, "RELEASE_NFO", "completed"),
                (md5_path, "RELEASE_MD5", "completed"),
                (distribution_movie, "RELEASE_MEDIA", "completed"),
            ]
        ],
    }
    write_json(output / "result.json", result)
    progress.report(100, "Release files ready", uploaded=total if upload_enabled else 0, total_images=total)
    return result


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "--metadata":
        from bdrip.release.media import imdb_metadata

        try:
            with contextlib.redirect_stdout(sys.stderr):
                info = imdb_metadata(sys.argv[2])
            value = {
                "schema_version": METADATA_SCHEMA,
                "imdb_id": sys.argv[2],
                "provider": metadata_provider(),
                "fetched_at": datetime.now(UTC).isoformat(),
                "metadata": info,
            }
            checked_metadata(value, sys.argv[2], metadata_provider())
        except Exception as error:
            status = getattr(error, "status_code", None)
            print(
                json.dumps(
                    {
                        "error_type": type(error).__name__,
                        "http_status": status if type(status) is int else None,
                    }
                ),
                file=sys.stderr,
            )
            raise SystemExit(3) from None
        print(json.dumps(value, ensure_ascii=False))
        return
    request = json.loads(Path(sys.argv[1]).read_text())
    token = os.environ.get("TU_TTG_TOKEN", "")
    secrets = [token, quote(token, safe=""), quote_plus(token), request["details"]["tracker"]]

    def redact(value):
        for secret in secrets:
            if secret:
                value = value.replace(secret, "[redacted]")
        return value

    class SecretFilter(logging.Filter):
        def filter(self, record):
            record.msg, record.args = redact(record.getMessage()), ()
            return True

    handler = logging.StreamHandler()
    handler.addFilter(SecretFilter())
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)
    try:
        run(request, token)
    except Exception as error:
        print("Release generation failed: " + redact(str(error)), file=sys.stderr, flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
