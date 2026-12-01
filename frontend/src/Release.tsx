import { t as tr } from "./i18n";
import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api, readable } from "./api";
import type { Artifact, Config, Job, ReleaseDetails } from "./types";
import { ArtifactArchive } from "./ArtifactArchive";
import { ReleaseDescription } from "./ReleaseDescription";
import { ReleaseNaming } from "./ReleaseNaming";
import { PosterPicker } from "./PosterPicker";
import { checkedPoster, descriptionPoster, withoutPoster } from "./posters";

function releaseDraft(job: Job): Partial<ReleaseDetails> {
  const details: Partial<ReleaseDetails> = job.analysis.release_details ?? {};
  const result = job.analysis.release_result;
  const draft = {
    ...details,
    ...(!details.movie_description?.trim() &&
    result?.auto_movie_description &&
    !job.analysis.shared_release_details?.snapshot_differs
      ? {
          movie_description: result.details?.movie_description ?? "",
          poster_url: details.poster_url ?? result.details?.poster_url,
        }
      : {}),
  };
  return {
    ...draft,
    movie_description: withoutPoster(draft.movie_description ?? ""),
    poster_url:
      draft.poster_url ??
      checkedPoster(descriptionPoster(draft.movie_description ?? "")),
  };
}

export function Release({
  job,
  config,
  controls,
}: {
  job: Job;
  config: Config;
  controls: ReactNode;
}) {
  const query = useQueryClient();
  const [preview, setPreview] = useState<"draft" | "files">(
    job.analysis.release_result ? "files" : "draft",
  );
  const [details, setDetails] = useState<ReleaseDetails>({
    chinese_name: "",
    extra_description: "",
    movie_description: "",
    tracker: "",
    source: "",
    upload_screenshots: false,
    ...releaseDraft(job),
  });
  const edited = useRef(false);
  const nameEdited = useRef(false);
  const descriptionEdited = useRef(false);
  const posterEdited = useRef(false);
  const [descriptionCandidate, setDescriptionCandidate] = useState<
    string | null
  >(null);
  const [generatedSource, setGeneratedSource] = useState<string>();
  const shared = job.analysis.shared_release_details;
  const sharedRevision = shared?.revision ?? 0;
  const [loadedRevision, setLoadedRevision] = useState(sharedRevision);
  const staleShared = edited.current && loadedRevision !== sharedRevision;
  const savedDetails = JSON.stringify(releaseDraft(job));
  const naming = job.analysis.release_naming;
  useEffect(() => {
    const suggested = naming?.result;
    setDetails((current) => ({
      ...current,
      ...(!nameEdited.current &&
      !current.chinese_name.trim() &&
      suggested?.chinese_name &&
      !suggested.needs_review
        ? { chinese_name: suggested.chinese_name }
        : {}),
      ...(!descriptionEdited.current &&
      !current.movie_description.trim() &&
      naming?.description
        ? { movie_description: withoutPoster(naming.description) }
        : {}),
      ...(!posterEdited.current &&
      !current.poster_url &&
      (naming?.poster_url || naming?.description)
        ? {
            poster_url: checkedPoster(
              naming.poster_url || descriptionPoster(naming.description ?? ""),
            ),
          }
        : {}),
    }));
  }, [naming]);
  useEffect(() => {
    if (!edited.current) {
      setLoadedRevision(sharedRevision);
      setDetails({
        chinese_name: "",
        extra_description: "",
        tracker: "",
        source: "",
        upload_screenshots: false,
        movie_description: "",
        ...JSON.parse(savedDetails),
      });
    }
  }, [savedDetails, sharedRevision]);
  const [saved, setSaved] = useState(false);
  const [descriptionPending, setDescriptionPending] = useState(false);
  const task = [...job.tasks]
    .filter((t) => t.type === "generate_release")
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const active = job.tasks.some(
    (t) =>
      !["quality", "metadata"].includes(t.lane ?? "pipeline") &&
      ["QUEUED", "RUNNING"].includes(t.status),
  );
  const available = !job.tasks.some(
    (t) =>
      t.type === "generate_release" && ["QUEUED", "RUNNING"].includes(t.status),
  );
  const canGenerate =
    ["WAITING_FOR_RELEASE_DETAILS", "GENERATING_RELEASE", "COMPLETE"].includes(
      job.state,
    ) && !active;
  const result = job.analysis.release_result;
  const submit = useMutation({
    mutationFn: (start: boolean) =>
      api<Job>(
        `/jobs/${job.id}/release`,
        { ...details, shared_revision: loadedRevision },
        start ? "POST" : "PATCH",
      ),
    onSuccess: (updated, start) => {
      edited.current = false;
      setLoadedRevision(updated.analysis.shared_release_details?.revision ?? 0);
      query.setQueryData(["job", job.id], updated);
      setSaved(!start);
    },
    onError: () => query.invalidateQueries({ queryKey: ["job", job.id] }),
  });
  const convert = useMutation({
    mutationFn: (source: string) =>
      api<{ source: string }>("/release/source-description", { source }),
    onSuccess: (result, original) => {
      edited.current = true;
      // Preserve any newer input if the user types while the request is pending.
      setDetails((current) =>
        current.source === original
          ? { ...current, source: result.source }
          : current,
      );
      setSaved(false);
      submit.reset();
    },
  });
  function change(field: keyof ReleaseDetails, value: string | boolean) {
    edited.current = true;
    if (field === "chinese_name") nameEdited.current = true;
    if (field === "movie_description") descriptionEdited.current = true;
    if (field === "poster_url") posterEdited.current = true;
    setDetails({ ...details, [field]: value });
    setSaved(false);
    submit.reset();
    if (field === "source") convert.reset();
  }
  function applyDescription(text: string, poster?: string) {
    edited.current = true;
    descriptionEdited.current = true;
    setDetails((current) => ({
      ...current,
      movie_description: withoutPoster(text),
      ...(!posterEdited.current && !current.poster_url && poster
        ? { poster_url: poster }
        : {}),
    }));
    setDescriptionCandidate(null);
    setSaved(false);
    submit.reset();
  }
  function loadShared() {
    edited.current = false;
    setDetails({ ...details, ...releaseDraft(job) });
    setLoadedRevision(sharedRevision);
    setSaved(false);
    submit.reset();
    convert.reset();
  }
  function generate(event: FormEvent) {
    event.preventDefault();
    if (canGenerate && available && !staleShared && !descriptionPending)
      submit.mutate(true);
  }
  const files = result
    ? job.artifacts.filter(
        (a) =>
          result.artifacts.some(
            (r) => r.path === a.path && r.kind === a.artifact_type,
          ) &&
          [
            "RELEASE_BBCODE",
            "RELEASE_NFO",
            "RELEASE_MD5",
            "RELEASE_TORRENT",
            "RELEASE_ENCODER_INFO",
          ].includes(a.artifact_type),
      )
    : [];
  return (
    <div className="release-page">
      <div className="workspace-section-heading">
        <div>
          <div className="eyebrow">{tr("SHARED DETAILS · ENCODE OUTPUT")}</div>
          <h2>{tr("Prepare your release")}</h2>
          <p>
            {tr(
              "Shape the details, review the text, then generate your package.",
            )}
          </p>
        </div>
        <span className="badge">
          {result
            ? tr("Files ready")
            : saved
              ? tr("Draft saved")
              : tr("Draft anytime")}
        </span>
      </div>
      <div className="release-readiness" aria-label={tr("Release readiness")}>
        <span
          className={
            details.chinese_name.trim() &&
            details.source.trim() &&
            details.tracker.trim()
              ? "ready"
              : ""
          }
        >
          {tr("Release details")}
        </span>
        <span
          className={
            [
              "WAITING_FOR_RELEASE_DETAILS",
              "GENERATING_RELEASE",
              "COMPLETE",
            ].includes(job.state)
              ? "ready"
              : ""
          }
        >
          {tr("Final comparison pairs")}
        </span>
        <span className={canGenerate ? "ready" : ""}>
          {tr("Ready to generate")}
        </span>
      </div>
      {job.analysis.remux_revision && canGenerate && !result && (
        <p className="callout needs-input">
          {tr(
            "The revised MKV is ready. Generate release files below to create a new BBCode, torrent, MD5, and NFO from this version.",
          )}
        </p>
      )}
      {job.remux?.available && (
        <p className="muted">
          {tr("Need different audio or subtitles?")}{" "}
          <Link to={`/jobs/${job.id}/tracks`}>
            {tr("Edit tracks and remux")}
          </Link>{" "}
          {tr("using the retained encoded video.")}
        </p>
      )}
      <details className="workspace-disclosure release-sharing">
        <summary>{tr("Source sharing & approval")}</summary>{" "}
        <p className="muted">
          {tr(
            "Release information is saved for this source video and shared by all its encodes, including future jobs.",
          )}
          {shared && (
            <>
              {" "}
              {tr("Last updated from")}{" "}
              {shared.source_job_available === false ? (
                <span>
                  {shared.title} {tr("(removed job)")}
                </span>
              ) : (
                <Link to={`/jobs/${shared.source_job_id}/release`}>
                  {shared.title}
                </Link>
              )}
              .
            </>
          )}
        </p>
        <p className={shared?.approved ? "muted" : ""}>
          {shared?.approved
            ? tr(
                "Release information approved for all encodes of this source. Each release starts automatically when its final screenshots are ready.",
              )
            : tr(
                "Generating a release also approves this information for every encode of this source. Saving details alone keeps it as a draft.",
              )}
        </p>
      </details>
      {staleShared && (
        <div className="callout needs-input" role="alert">
          <p>
            {tr(
              "Release information changed in another encoding. Your unsaved edits are kept here. Load the shared information before saving or generating files.",
            )}
          </p>
          <button type="button" className="secondary" onClick={loadShared}>
            {tr("Load shared release information")}
          </button>
        </div>
      )}
      {shared?.snapshot_differs && (result || !available) && (
        <p className="callout needs-input">
          {available
            ? tr(
                "The existing release files use older information. Generate files again to apply the shared information to this encode.",
              )
            : tr(
                "This release task uses its saved information. The updated shared information can be used the next time you generate files.",
              )}
        </p>
      )}
      {!canGenerate && !task && (
        <p className="muted">
          {tr(
            "Save your release details now while analysis or encoding runs. File generation and uploads become available after choosing and rendering final pairs in",
          )}{" "}
          <Link to={`/jobs/${job.id}/review`}>{tr("Screenshots")}</Link>.
        </p>
      )}
      <div className="release-workspace">
        <div className="release-edit-column">
          <section
            className={`release-form ${job.state === "WAITING_FOR_RELEASE_DETAILS" ? "needs-input" : ""}`}
          >
            <details className="release-editor" open>
              <summary>
                {result
                  ? tr("Edit release details and regenerate files")
                  : tr("Release details")}
              </summary>
              <form onSubmit={generate}>
                <fieldset
                  disabled={!available || submit.isPending || convert.isPending}
                >
                  <label>
                    {tr("Chinese name")}
                    <input
                      required
                      maxLength={300}
                      value={details.chinese_name}
                      onChange={(e) => change("chinese_name", e.target.value)}
                      placeholder={tr("Chinese name")}
                    />
                  </label>
                  <details className="release-assistance">
                    <summary>{tr("Naming assistance")}</summary>
                    <ReleaseNaming
                      job={job}
                      name={details.chinese_name}
                      description={details.movie_description}
                      disabled={
                        !available || submit.isPending || convert.isPending
                      }
                      onApply={(text) => change("chinese_name", text)}
                    />
                  </details>
                  <label>
                    {tr("Source")}
                    <input
                      required
                      maxLength={1000}
                      value={details.source}
                      onChange={(e) => change("source", e.target.value)}
                      placeholder={tr("1080p Blu-ray AVC DTS-HD MA 5.1-GROUP")}
                      aria-describedby="release-source-help"
                    />
                  </label>
                  <p id="release-source-help" className="muted">
                    {tr(
                      "Original disc or source release used for this encode. This text is saved in the NFO and BBCode. You can paste a dotted release name and convert it below, then edit the result.",
                    )}
                  </p>
                  <button
                    type="button"
                    className="secondary"
                    disabled={!details.source.trim() || convert.isPending}
                    onClick={() => convert.mutate(details.source)}
                  >
                    {convert.isPending
                      ? tr("Converting…")
                      : tr("Convert dotted name")}
                  </button>
                  <p className="muted">
                    {tr(
                      "Conversion removes the dotted movie title/year prefix, replaces separator dots with spaces and @ with -, and keeps channel numbers such as 5.1 and 7.1.",
                    )}
                  </p>
                  {convert.error && (
                    <p className="error" role="alert">
                      {tr(convert.error.message)}
                    </p>
                  )}
                  <label>
                    {tr("Extra description (optional)")}
                    <textarea
                      aria-label={tr("Extra description (optional)")}
                      aria-describedby="release-extra-description-help"
                      maxLength={6000}
                      rows={3}
                      value={details.extra_description}
                      onChange={(e) =>
                        change("extra_description", e.target.value)
                      }
                      placeholder={tr("e.g. Dual audio · Embedded subtitles")}
                    />
                    <small id="release-extra-description-help">
                      {tr(
                        "Added beside the Chinese name in the release post heading.",
                      )}
                    </small>
                  </label>
                  <details className="release-assistance" open>
                    <summary>{tr("Movie information & PT-Gen")}</summary>
                    <ReleaseDescription
                      key={job.id}
                      jobId={job.id}
                      imdbId={job.imdb_id}
                      sourceUrl={generatedSource || naming?.source_url}
                      backgroundAttempted={Boolean(naming)}
                      backgroundPending={job.tasks.some(
                        (t) =>
                          t.type === "name_release" &&
                          ["QUEUED", "RUNNING"].includes(t.status),
                      )}
                      description={details.movie_description}
                      onApply={applyDescription}
                      onPreview={(text) => {
                        setDescriptionCandidate(text);
                        setPreview("draft");
                      }}
                      onSourceChange={setGeneratedSource}
                      disabled={
                        !available || submit.isPending || convert.isPending
                      }
                      onPendingChange={setDescriptionPending}
                    />
                  </details>
                  <label>
                    {tr("Tracker announce URL")}
                    <input
                      required
                      type="text"
                      maxLength={4096}
                      autoComplete="off"
                      spellCheck={false}
                      value={details.tracker}
                      onChange={(e) => change("tracker", e.target.value)}
                      placeholder={tr(
                        "https://tracker.example/announce?passkey=…",
                      )}
                    />
                    <small>
                      {tr(
                        "HTTP, HTTPS, or UDP. Include your tracker passkey when required.",
                      )}
                    </small>
                  </label>
                  <label className="checkbox">
                    <input
                      type="checkbox"
                      disabled={!canGenerate}
                      checked={details.upload_screenshots}
                      onChange={(e) =>
                        change("upload_screenshots", e.target.checked)
                      }
                    />
                    {tr("Upload screenshots to TTG")}
                  </label>
                  <p className="muted">
                    {tr(
                      "When unchecked, no screenshots are uploaded and the BBCode screenshot section stays empty.",
                    )}
                  </p>
                  <div className="screenshot-actions">
                    <button
                      type="button"
                      className="secondary"
                      disabled={
                        !details.chinese_name.trim() ||
                        !details.tracker.trim() ||
                        !details.source.trim() ||
                        convert.isPending ||
                        descriptionPending ||
                        staleShared
                      }
                      onClick={() => submit.mutate(false)}
                    >
                      {tr("Save details")}
                    </button>
                    <button
                      type="submit"
                      disabled={
                        !canGenerate ||
                        staleShared ||
                        (details.upload_screenshots &&
                          !config.release?.upload_configured) ||
                        convert.isPending ||
                        descriptionPending
                      }
                    >
                      {submit.isPending
                        ? tr("Saving…")
                        : details.upload_screenshots
                          ? tr("Generate files & upload screenshots")
                          : tr("Generate files")}
                    </button>
                  </div>
                </fieldset>
                {saved && <p role="status">{tr("Release details saved.")}</p>}
                {submit.error && (
                  <p className="error" role="alert">
                    {tr(submit.error.message)}
                  </p>
                )}
              </form>
              {details.upload_screenshots &&
                !config.release?.upload_configured && (
                  <p className="attention-text">
                    {tr(
                      "Screenshot uploads need a TTG image-host API token. Set",
                    )}{" "}
                    <code>{tr("TU_TTG_TOKEN")}</code> {tr("in the server’s ")}
                    <code>{tr(".env")}</code>{" "}
                    {tr(
                      "file, then restart the API and worker, or uncheck uploads to generate files now.",
                    )}
                  </p>
                )}
              <p className="muted">
                {tr(
                  "Successful image uploads are saved and reused on retry. The torrent contains the MKV, NFO, and MD5 files. Preview the release text and download the torrent below.",
                )}
              </p>
            </details>
          </section>
          {task?.status !== "SUCCEEDED" && controls}
          {task && ["QUEUED", "RUNNING"].includes(task.status) && (
            <section role="status">
              <h3>
                {String(
                  task.progress_detail.phase ?? "Release generation queued",
                )}
              </h3>
              {typeof task.progress_detail.uploaded === "number" && (
                <p>
                  {task.progress_detail.uploaded} {tr("of")}{" "}
                  {task.progress_detail.total_images}{" "}
                  {tr("screenshots uploaded")}
                </p>
              )}
              {typeof task.progress_detail.completed_pieces === "number" && (
                <p>
                  {task.progress_detail.completed_pieces} {tr("of")}{" "}
                  {task.progress_detail.total_pieces} {tr("torrent pieces")}
                </p>
              )}
            </section>
          )}
        </div>
        <aside
          className="release-preview-column"
          aria-label={tr("Release preview")}
        >
          {result && (
            <div
              className="segmented-control"
              role="group"
              aria-label={tr("Release preview")}
            >
              <button
                type="button"
                className={preview === "draft" ? "" : "secondary"}
                aria-pressed={preview === "draft"}
                onClick={() => setPreview("draft")}
              >
                {tr("Current draft")}
              </button>
              <button
                type="button"
                className={preview === "files" ? "" : "secondary"}
                aria-pressed={preview === "files"}
                onClick={() => setPreview("files")}
              >
                {tr("Generated package")}
              </button>
            </div>
          )}
          <div hidden={preview !== "files" || !result}>
            {result && (
              <section>
                <h2>{tr("Release files ready")}</h2>
                <p>
                  {result.upload_screenshots === false
                    ? tr(
                        "Screenshots were not uploaded; the BBCode screenshot section is empty.",
                      )
                    : tr("{value1} screenshots uploaded.", {
                        value1: result.uploaded_images,
                      })}{" "}
                  {tr("Torrent pieces verified against the release files.")}
                </p>
                <div className="screenshot-actions">
                  {files
                    .filter((a) => a.artifact_type === "RELEASE_TORRENT")
                    .map((a) => (
                      <a
                        className="button secondary"
                        href={`/api/artifacts/${a.id}`}
                        key={a.id}
                      >
                        {tr(readable(a.artifact_type.replace("RELEASE_", "")))}{" "}
                        ↓
                      </a>
                    ))}
                </div>
                <ReleaseTextPreview
                  key={result.task_id}
                  files={files}
                  revision={result.task_id}
                />
                <p className="artifact-path">
                  {tr("Release folder:")}{" "}
                  <code>
                    {result.package_storage ?? tr("completed")}/
                    {result.bundle_path ?? result.package_path}
                  </code>
                </p>
                {result.torrent_path && (
                  <p className="artifact-path">
                    {tr("Torrent:")}{" "}
                    <code>
                      {result.torrent_storage ?? tr("torrents")}/
                      {result.torrent_path}
                    </code>
                  </p>
                )}
                <p className="artifact-path">
                  {tr("Info hash: ")}
                  <code>{result.infohash}</code>
                </p>
                {result.warnings.map((warning) => (
                  <p className="muted" key={warning}>
                    {warning}
                  </p>
                ))}
              </section>
            )}
          </div>
          <div hidden={preview === "files" && !!result}>
            <section className="release-draft-preview">
              <h2>{tr("PT-Gen description")}</h2>
              {descriptionCandidate !== null && (
                <p className="scope-note" role="status">
                  {tr(
                    "Generated preview — apply or discard it in Movie information.",
                  )}
                </p>
              )}
              {descriptionCandidate !== null && (
                <pre aria-label={tr("Generated PT-Gen description")}>
                  {descriptionCandidate}
                </pre>
              )}
              <label>
                {tr("PT-Gen description (BBCode, optional)")}
                <textarea
                  aria-label={tr("PT-Gen description (BBCode, optional)")}
                  aria-describedby="release-movie-description-help"
                  maxLength={100000}
                  rows={24}
                  disabled={!available || submit.isPending || convert.isPending}
                  value={details.movie_description}
                  onChange={(e) => change("movie_description", e.target.value)}
                  placeholder={tr(
                    "Generated automatically when available. You can edit or replace the text.",
                  )}
                />
                <small id="release-movie-description-help">
                  {tr(
                    "Generated by default and fully editable. Your saved text is used in the BBCode post. If left blank, release generation fetches movie details automatically, with a built-in fallback.",
                  )}
                </small>
              </label>
            </section>
          </div>
        </aside>
      </div>
      <PosterPicker
        jobId={job.id}
        imdbId={job.imdb_id}
        sourceUrl={generatedSource || naming?.source_url}
        description={details.movie_description}
        posterUrl={details.poster_url ?? ""}
        onApply={(url) => change("poster_url", url)}
        disabled={!available || submit.isPending || convert.isPending}
      />
      <details className="workspace-disclosure">
        <summary>{tr("Previous release files")}</summary>
        <ArtifactArchive job={job} />
      </details>
    </div>
  );
}

function ReleaseTextPreview({
  files,
  revision,
}: {
  files: Artifact[];
  revision: string;
}) {
  const texts = files.filter(
    (file) => file.artifact_type !== "RELEASE_TORRENT",
  );
  const [selected, setSelected] = useState("");
  const file =
    texts.find((item) => item.id === selected) ??
    texts.find((item) => item.artifact_type === "RELEASE_BBCODE") ??
    texts[0];
  const preview = useQuery({
    queryKey: ["artifact-preview", file?.id, revision],
    queryFn: () =>
      api<{ filename: string; text: string; truncated: boolean }>(
        `/artifacts/${file!.id}/preview`,
      ),
    enabled: Boolean(file),
  });
  if (!file) return null;
  return (
    <div className="release-text-preview">
      <h3>{tr("Text preview")}</h3>
      <div
        className="screenshot-actions"
        role="group"
        aria-label={tr("Release text files")}
      >
        {texts.map((item) => (
          <button
            key={item.id}
            type="button"
            aria-pressed={file.id === item.id}
            className={file.id === item.id ? "" : "secondary"}
            onClick={() => setSelected(item.id)}
          >
            {item.artifact_type === "RELEASE_ENCODER_INFO"
              ? tr("Encoder notes")
              : item.artifact_type.replace("RELEASE_", "")}
          </button>
        ))}
      </div>
      {preview.isPending && <p role="status">{tr("Loading preview…")}</p>}
      {preview.error && (
        <p className="error" role="alert">
          {tr(preview.error.message)}
        </p>
      )}
      {preview.data && (
        <>
          <p className="artifact-path">{preview.data.filename}</p>
          <pre
            tabIndex={0}
            aria-label={tr("{value1} preview", {
              value1: preview.data.filename,
            })}
          >
            {preview.data.text}
          </pre>
          {preview.data.truncated && (
            <p className="muted">
              {tr("Showing the first 1 MiB.")}{" "}
              <a href={`/api/artifacts/${file.id}`}>
                {tr("Download the full file")}
              </a>
              .
            </p>
          )}
        </>
      )}
    </div>
  );
}
