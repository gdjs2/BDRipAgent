import { t as tr, locale } from "./i18n";
import { FinalMedia } from "./MediaPreview";
import { useState } from "react";
import { Link } from "react-router-dom";
import { readable, size } from "./api";
import type { Artifact, Job } from "./types";
import { ArtifactArchive } from "./ArtifactArchive";

const groups = ["All files", "Release", "Backups", "Media", "Analysis", "Logs"];
function group(file: Artifact) {
  if (file.info?.backup) return "Backups";
  if (
    file.artifact_type.startsWith("RELEASE_") ||
    ["FINAL_MKV", "SMOKE_TEST_MKV"].includes(file.artifact_type)
  )
    return "Release";
  if (file.artifact_type === "LOG") return "Logs";
  if (/^(AUDIO|SUBTITLE|SCREENSHOT)/.test(file.artifact_type)) return "Media";
  return "Analysis";
}
export function Artifacts({ job }: { job: Job }) {
  const [filter, setFilter] = useState(
    job.artifacts.some((file) => file.artifact_type.startsWith("RELEASE_"))
      ? "Release"
      : "All files",
  );
  const [search, setSearch] = useState("");
  const [limit, setLimit] = useState(20);
  const files = [...job.artifacts]
    .reverse()
    .filter(
      (file) =>
        (filter === "All files" || group(file) === filter) &&
        `${file.path} ${readable(file.artifact_type)}`
          .toLowerCase()
          .includes(search.toLowerCase()),
    );
  return (
    <>
      <FinalMedia key={job.id} job={job} />
      <ArtifactArchive job={job} />
      <section className="artifacts-panel">
        <div className="section-heading">
          <h2>{tr("Generated artifacts")}</h2>
          <span>
            {job.artifacts.length} {tr("files")}
          </span>
        </div>
        <p>
          {tr(
            "Find release files, media, analysis reports, and logs. Read generated text in the ",
          )}
          <Link to={`/jobs/${job.id}/release`}>{tr("Release tab")}</Link>.
        </p>
        <div
          className="artifact-filters"
          role="group"
          aria-label={tr("Artifact categories")}
        >
          {groups.map((name) => (
            <button
              type="button"
              key={name}
              className={name === filter ? "" : "secondary"}
              aria-pressed={name === filter}
              onClick={() => {
                setFilter(name);
                setLimit(20);
              }}
            >
              {tr(name)}
            </button>
          ))}
        </div>
        <label>
          {tr("Find a file")}
          <input
            type="search"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setLimit(20);
            }}
            placeholder={tr("Search names or file types")}
          />
        </label>
        <div className="artifact-list">
          {files.slice(0, limit).map((file) => (
            <article className="artifact-row" key={file.id}>
              <div className="grow">
                <strong>{file.path.split("/").pop()}</strong>
                <small>
                  {tr(readable(file.artifact_type))} · {size(file.size)}
                </small>
                {file.info?.backup && (
                  <small className="backup-expiry">
                    {file.info.backup.expires_at
                      ? tr("Backup · expires {value1}", {
                          value1: new Date(
                            file.info.backup.expires_at,
                          ).toLocaleString(locale()),
                        })
                      : tr("Backup · kept until manually deleted")}
                  </small>
                )}
                <details>
                  <summary>{tr("File location")}</summary>
                  <code>{file.path}</code>
                </details>
              </div>
              <a
                className="artifact-open"
                href={`/api/artifacts/${file.id}`}
                target="_blank"
                rel="noreferrer"
                aria-label={tr("Open {value1}", {
                  value1: file.path.split("/").pop(),
                })}
              >
                {tr("Open ↗")}
              </a>
            </article>
          ))}
        </div>
        {!files.length && (
          <p className="muted">
            {job.artifacts.length
              ? tr("No files match this filter.")
              : tr("Files will appear as processing finishes.")}
          </p>
        )}
        {files.length > limit && (
          <button className="secondary" onClick={() => setLimit(limit + 20)}>
            {tr("Show more (")}
            {files.length - limit} {tr("remaining)")}
          </button>
        )}
      </section>
    </>
  );
}
