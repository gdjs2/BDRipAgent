import { t as tr } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { Link } from "react-router-dom";
import { PosterPicker } from "./PosterPicker";

type Generated = { description: string; source_url: string; provider: string };
type Status = {
  available: boolean;
  douban_cookie?: boolean;
  tmdb_key?: boolean;
  imdb_cookie?: boolean;
};

export function ReleaseDescription({
  jobId,
  imdbId,
  sourceUrl,
  backgroundAttempted,
  backgroundPending,
  description,
  onApply,
  disabled,
  onPendingChange,
}: {
  jobId: string;
  imdbId?: string | null;
  sourceUrl?: string;
  backgroundAttempted: boolean;
  backgroundPending: boolean;
  description: string;
  onApply: (text: string) => void;
  disabled: boolean;
  onPendingChange: (pending: boolean) => void;
}) {
  const [url, setUrl] = useState(
    sourceUrl || (imdbId ? `https://www.imdb.com/title/${imdbId}/` : ""),
  );
  const [candidate, setCandidate] = useState<Generated | null>(null);
  const [applied, setApplied] = useState(false);
  const current = useRef(description);
  const autoAttempted = useRef(Boolean(description.trim()));
  const urlEdited = useRef(false);
  useEffect(() => {
    if (sourceUrl && !urlEdited.current) setUrl(sourceUrl);
  }, [sourceUrl]);
  current.current = description;
  const status = useQuery({
    queryKey: ["release-description-status"],
    queryFn: () => api<Status>("/release/description/status"),
    staleTime: 30000,
  });
  const generate = useMutation({
    mutationFn: (request: { url: string; original: string }) =>
      api<Generated>(`/jobs/${jobId}/release/description`, {
        url: request.url,
      }),
    onSuccess: (result, request) => {
      // Text entered while the provider was responding always stays intact.
      if (!request.original && !current.current && !disabled) {
        onApply(result.description);
        setApplied(true);
      } else {
        setCandidate(result);
      }
    },
  });
  useEffect(() => {
    onPendingChange(generate.isPending);
  }, [generate.isPending, onPendingChange]);
  const mutate = generate.mutate;
  useEffect(() => {
    if (description.trim() || backgroundAttempted) autoAttempted.current = true;
    if (
      autoAttempted.current ||
      disabled ||
      !imdbId ||
      !status.data?.available ||
      url !== `https://www.imdb.com/title/${imdbId}/`
    )
      return;
    autoAttempted.current = true;
    mutate({ url, original: description });
  }, [
    description,
    disabled,
    imdbId,
    status.data?.available,
    url,
    mutate,
    backgroundAttempted,
  ]);
  function requestGeneration() {
    if (
      disabled ||
      backgroundPending ||
      generate.isPending ||
      !url.trim() ||
      !status.data?.available
    )
      return;
    setCandidate(null);
    setApplied(false);
    autoAttempted.current = true;
    generate.mutate({ url: url.trim(), original: description });
  }
  return (
    <div className="release-description-generator">
      <h3>{tr("Generate movie description")}</h3>
      <p>
        {tr(
          "An empty description is generated automatically from the job’s IMDb entry and stays editable. Use a Douban link for Chinese titles, synopsis, cast and awards, or an IMDb or TMDB movie link.",
        )}
      </p>
      {status.data?.available === false || status.error ? (
        <p className="attention-text" role="status">
          {tr(
            "The description service is unavailable. You can still enter or paste a description below.",
          )}{" "}
          <button
            type="button"
            className="text-button"
            onClick={() => status.refetch()}
          >
            {tr("Check again")}
          </button>
        </p>
      ) : status.data?.available ? (
        <p className="muted">
          {tr("Douban cookie:")}{" "}
          {status.data.douban_cookie ? tr("configured") : tr("not configured")}
          {" · "}
          {tr("TMDB key:")}{" "}
          {status.data.tmdb_key ? tr("configured") : tr("not configured")}
          {" · "}
          <Link to="/system">{tr("Manage Douban connection")}</Link>
        </p>
      ) : null}
      <label>
        {tr("Movie information URL")}
        <input
          type="text"
          maxLength={2000}
          value={url}
          disabled={disabled || generate.isPending || backgroundPending}
          onChange={(event) => {
            urlEdited.current = true;
            autoAttempted.current = true;
            setUrl(event.target.value);
            setCandidate(null);
            setApplied(false);
            generate.reset();
          }}
          placeholder={tr("https://movie.douban.com/subject/26967871/")}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              requestGeneration();
            }
          }}
        />
      </label>
      <button
        type="button"
        className="secondary"
        disabled={
          disabled ||
          backgroundPending ||
          generate.isPending ||
          !url.trim() ||
          !status.data?.available
        }
        onClick={requestGeneration}
      >
        {generate.isPending
          ? tr("Generating description…")
          : tr("Generate description")}
      </button>
      {generate.isPending && (
        <p role="status">{tr("Fetching movie information…")}</p>
      )}
      {generate.error && (
        <p className="error" role="alert">
          {tr(generate.error.message)}
        </p>
      )}
      {applied && (
        <p role="status">
          {tr(
            "Movie description filled in below. Review it and save your release details.",
          )}
        </p>
      )}
      {candidate && (
        <div>
          <p>
            {tr(
              "Your current description is kept below. Review the generated version before replacing it.",
            )}
          </p>
          <label>
            {tr("Generated movie description")}
            <textarea readOnly rows={8} value={candidate.description} />
          </label>
          <div className="actions">
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                onApply(candidate.description);
                setCandidate(null);
                setApplied(true);
              }}
            >
              {description
                ? tr("Replace movie description")
                : tr("Use generated description")}
            </button>
            <button
              type="button"
              className="secondary"
              onClick={() => setCandidate(null)}
            >
              {tr("Discard generated description")}
            </button>
          </div>
        </div>
      )}
      <PosterPicker
        jobId={jobId}
        url={url}
        description={description}
        onApply={onApply}
        disabled={
          disabled ||
          generate.isPending ||
          (backgroundPending && !description.trim())
        }
      />
    </div>
  );
}
