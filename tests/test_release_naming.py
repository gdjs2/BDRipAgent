import pytest
from pydantic import SecretStr, ValidationError

from backend.app import queue, release_description
from shared.db import session
from shared.models import MovieJob
from shared.release_naming import ReleaseNamingResult, check_identity

DESCRIPTION = (
    "◎译　　名　寂静的朋友/你是不会当树吗(台)/喑哑的友人\n"
    "◎片　　名　Silent Friend\n◎IMDb链接 https://www.imdb.com/title/tt27811632/\n"
    "◎主　　演　梁朝伟\n◎简　　介　古老银杏树见证三个时代的人与自然。"
)


def answer(**changes):
    return {
        "chinese_name": "寂静的朋友/你是不会当树吗/喑哑的友人/「梁朝伟」",
        "primary_title": "寂静的朋友",
        "aliases": ["你是不会当树吗", "喑哑的友人"],
        "highlight_type": "cast",
        "highlight": "梁朝伟",
        "additional_note": "",
        "evidence": [
            {"field": "primary_title", "source_excerpt": "寂静的朋友"},
            {"field": "highlight", "source_excerpt": "梁朝伟"},
        ],
        "needs_review": False,
        "warnings": [],
        **changes,
    }


def naming_job(client, new_job):
    with session() as db:
        job = db.get(MovieJob, new_job["id"])
        job.imdb_id, job.title, job.year = "tt27811632", "Silent Friend", 2025
        db.commit()
    return new_job["id"]


def latest(client, ident):
    return next(
        t for t in reversed(client.get(f"/api/jobs/{ident}").json()["tasks"]) if t["type"] == "name_release"
    )


def test_title_format_removes_regions_and_slash_spaces_without_losing_nomination():
    result = ReleaseNamingResult.model_validate(
        answer(
            chinese_name="寂静的朋友 / 你是不会当树吗(台) / 喑哑的友人 /「金狮奖(提名)」",
            aliases=["你是不会当树吗(台)", "喑哑的友人"],
            highlight_type="award",
            highlight="金狮奖(提名)",
        )
    )
    assert result.chinese_name == "寂静的朋友/你是不会当树吗/喑哑的友人/「金狮奖(提名)」"
    assert result.aliases == ["你是不会当树吗", "喑哑的友人"]
    with pytest.raises(ValidationError, match="duplicate"):
        ReleaseNamingResult.model_validate(answer(aliases=["寂静的朋友(港)"]))
    with pytest.raises(ValidationError, match="match"):
        ReleaseNamingResult.model_validate(answer(chinese_name="另一部电影"))
    check_identity(DESCRIPTION, "tt27811632")
    with pytest.raises(ValueError, match="different IMDb"):
        check_identity(DESCRIPTION, "tt1234567")


def test_agent_uses_saved_prompt_validates_evidence_and_records_revision(client, tmp_path, monkeypatch):
    from agent import release_naming
    from shared.agent_prompts import saved_prompts
    from shared.paths import write_json

    text = "Use / without spaces and remove regional labels."
    client.put("/api/agent/prompts/release_naming", json={"revision": 0, "text": text})
    inventory = {"name": "Silent Friend (2025)", "imdb_id": "tt27811632", "douban_description": DESCRIPTION}
    write_json(tmp_path / "inventory.json", {**inventory, "agent_prompt": saved_prompts()["release_naming"]})
    events = []

    def review(**args):
        import json

        assert args["prompt"].startswith(text + "\n")
        assert args["images"] == []
        assert args["invoke"].keywords["web_search"] is False
        with pytest.raises(ValueError, match="excerpts"):
            args["validate"](
                json.dumps(answer(evidence=[{"field": "highlight", "source_excerpt": "伪造奖项"}]))
            )
        args["on_event"]({"type": "prompt", "text": args["prompt"]})
        return args["validate"](json.dumps(answer())), "thread"

    monkeypatch.setattr(release_naming, "validated_review", review)
    result = release_naming.CodexReleaseNamer(on_event=events.append).run(tmp_path)
    assert result["chinese_name"] == answer()["chinese_name"]
    assert events[0]["prompt_key"] == "release_naming" and events[0]["prompt_revision"] == 1


def test_new_job_queues_background_information_without_opening_release_page(client, environment, monkeypatch):
    from backend.app import main

    (environment.source_root / "New.mkv").write_bytes(b"fixture")
    environment.ptgen_api_token = SecretStr("test-token")
    monkeypatch.setattr(
        main,
        "job_identity",
        lambda body: {
            "title": "Silent Friend",
            "year": 2025,
            "imdb_id": "tt27811632",
            "imdb_metadata": None,
        },
    )
    job = client.post("/api/jobs", json={"source_path": "New.mkv", "imdb_id": "tt27811632"}).json()
    assert {t["type"] for t in job["tasks"]} == {"analyze", "name_release"}
    assert job["state"] == "ANALYZING_SOURCE"
    task = latest(client, job["id"])
    assert task["lane"] == "metadata"
    with session() as db:
        assert task["id"] in {t.id for t in queue.available(db, queue.settings(db))}


def test_ptgen_extraction_automatically_enqueues_naming_and_preserves_manual_details(
    client, new_job, monkeypatch
):
    from worker.pipeline import release_naming
    from worker.tasks import execute

    ident = naming_job(client, new_job)
    calls = []

    async def generate(body):
        calls.append(body.url)
        return {
            "description": DESCRIPTION,
            "provider": "douban",
            "source_url": "https://movie.douban.com/subject/26967871/",
        }

    monkeypatch.setattr(release_description, "generate", generate)
    response = client.post(f"/api/jobs/{ident}/release/description", json={"url": "tt27811632"})
    assert response.status_code == 200, response.text
    task = latest(client, ident)
    assert task["status"] == "QUEUED" and len(calls) == 1
    # Duplicate page requests do not duplicate agent tasks.
    client.post(f"/api/jobs/{ident}/release/description", json={"url": "tt27811632"})
    assert latest(client, ident)["id"] == task["id"]

    def review(ctx, **kwargs):
        assert kwargs["naming"]
        body = {
            "chinese_name": "我的手工片名",
            "source": "1080p Blu-ray",
            "tracker": "https://tracker.example/announce",
        }
        saved = client.patch(f"/api/jobs/{ident}/release", json=body)
        assert saved.status_code == 200, saved.text
        return answer()

    monkeypatch.setattr(release_naming, "review", review)
    execute(task["id"])
    job = client.get(f"/api/jobs/{ident}").json()
    assert latest(client, ident)["status"] == "SUCCEEDED"
    assert job["analysis"]["release_details"]["chinese_name"] == "我的手工片名"
    assert job["analysis"]["release_naming"]["result"]["chinese_name"] == answer()["chinese_name"]
    assert job["state"] == "ANALYZING_SOURCE"
    assert job["analysis"]["release_details"]["movie_description"] == DESCRIPTION


def test_background_fetch_checkpoint_survives_agent_failure_and_retry(
    client, new_job, environment, monkeypatch
):
    from worker.pipeline import release_naming
    from worker.tasks import execute

    ident = naming_job(client, new_job)
    environment.ptgen_api_token = SecretStr("test-token")
    calls = []

    async def generate(body):
        calls.append(body.url)
        return {"description": DESCRIPTION, "provider": "imdb", "source_url": body.url}

    monkeypatch.setattr(release_naming, "generate", generate)
    client.post(f"/api/jobs/{ident}/release/naming", json={})
    task = latest(client, ident)

    def fail(*args, **kwargs):
        raise RuntimeError("Test agent unavailable")

    monkeypatch.setattr(release_naming, "review", fail)
    execute(task["id"])
    assert latest(client, ident)["status"] == "FAILED"
    assert (
        client.get(f"/api/jobs/{ident}").json()["analysis"]["release_details"]["movie_description"]
        == DESCRIPTION
    )
    retry = client.post(f"/api/tasks/{task['id']}/retry")
    assert retry.status_code == 202, retry.text
    monkeypatch.setattr(release_naming, "review", lambda *args, **kwargs: answer())
    execute(retry.json()["id"])
    job = client.get(f"/api/jobs/{ident}").json()
    assert latest(client, ident)["status"] == "SUCCEEDED"
    assert calls == ["tt27811632"]
    assert job["analysis"]["release_details"]["chinese_name"] == answer()["chinese_name"]
    with session() as db:
        # Suggestions are not a source-wide approval or a persisted generation snapshot.
        assert "release_details" not in db.get(MovieJob, ident).analysis


def test_mismatched_metadata_is_rejected_and_routes_require_auth(client, new_job, monkeypatch):
    ident = naming_job(client, new_job)
    mismatched = DESCRIPTION.replace("tt27811632", "tt1234567")

    async def generate(body):
        return {"description": mismatched}

    monkeypatch.setattr(release_description, "generate", generate)
    response = client.post(f"/api/jobs/{ident}/release/description", json={"url": "tt1234567"})
    assert response.status_code == 409 and "different IMDb" in response.text
    assert not any(t["type"] == "name_release" for t in client.get(f"/api/jobs/{ident}").json()["tasks"])
    client.headers.clear()
    assert (
        client.post(f"/api/jobs/{ident}/release/naming", json={"description": DESCRIPTION}).status_code == 401
    )
    assert (
        client.post(f"/api/jobs/{ident}/release/description", json={"url": "tt27811632"}).status_code == 401
    )


def test_review_required_draft_does_not_fill_title(client, new_job):
    from backend.app.release_naming import apply_draft

    analysis = {"release_naming": {"description": DESCRIPTION, "result": answer(needs_review=True)}}
    result = apply_draft(analysis)
    assert "chinese_name" not in result["release_details"]
    assert result["release_details"]["movie_description"] == DESCRIPTION
    saved = {"chinese_name": "已保存", "movie_description": "用户简介"}
    assert apply_draft({**analysis, "release_details": saved})["release_details"] == saved


def test_manual_naming_explains_missing_configuration_and_rejects_invalid_text(client, new_job):
    ident = naming_job(client, new_job)
    response = client.post(f"/api/jobs/{ident}/release/naming", json={})
    assert response.status_code == 503 and "paste a movie description" in response.text
    for text in ["  \n", "bad\x00text"]:
        assert client.post(f"/api/jobs/{ident}/release/naming", json={"description": text}).status_code == 422


@pytest.mark.parametrize(
    "cover",
    [
        "https://img9.doubanio.com/view/photo/l_ratio_poster/public/p111.jpg",
        "https://m.media-amazon.com/images/M/MV5B111@._V1_.jpg",
    ],
)
def test_background_draft_never_changes_poster_selection(cover):
    from backend.app.release_naming import apply_draft

    draft = {"description": f"[img]{cover}[/img]\n\n{DESCRIPTION}", "poster_url": cover}
    for saved in ({}, {"poster_url": ""}, {"poster_url": cover}):
        details = apply_draft({"release_naming": draft, "release_details": saved})["release_details"]
        assert details["movie_description"] == DESCRIPTION
        assert details.get("poster_url", "") == saved.get("poster_url", "")


@pytest.mark.parametrize("imdb_fails", [False, True])
def test_automatic_metadata_resolves_douban_by_verified_imdb_id(environment, monkeypatch, imdb_fails):
    import asyncio

    from fastapi import HTTPException

    calls = []

    async def generate(body):
        calls.append(body.url)
        if body.url == "tt27811632":
            if imdb_fails:
                raise HTTPException(502, "IMDb unavailable")
            return {"description": "Title: Silent Friend", "provider": "imdb"}
        return {"description": DESCRIPTION, "provider": "douban"}

    async def search(path):
        assert path == "/api/douban/search?q=tt27811632&limit=2"
        return {"items": [{"sid": "26967871"}]}

    monkeypatch.setattr(release_description, "generate", generate)
    monkeypatch.setattr(release_description, "request_ptgen", search)
    result = asyncio.run(
        release_description.generate_for_naming(release_description.GenerateDescription(url="tt27811632"))
    )
    assert result["provider"] == "douban" and result["description"] == DESCRIPTION
    assert calls == ["tt27811632", "https://movie.douban.com/subject/26967871/"]


@pytest.mark.parametrize(
    "candidate", [DESCRIPTION.replace("tt27811632", "tt1234567"), "同名电影但没有 IMDb 链接"]
)
def test_automatic_metadata_never_accepts_unverified_douban_search_result(
    environment, monkeypatch, candidate
):
    import asyncio

    async def generate(body):
        return (
            {"description": "Title: Silent Friend", "provider": "imdb"}
            if body.url == "tt27811632"
            else {"description": candidate}
        )

    async def search(path):
        return {"items": [{"sid": "26967871"}]}

    monkeypatch.setattr(release_description, "generate", generate)
    monkeypatch.setattr(release_description, "request_ptgen", search)
    result = asyncio.run(
        release_description.generate_for_naming(release_description.GenerateDescription(url="tt27811632"))
    )
    assert result["provider"] == "imdb" and result["naming_warnings"]
