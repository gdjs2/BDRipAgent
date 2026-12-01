import { t as tr } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";
import { Link } from "react-router-dom";
import {
  movieIdentifiers,
  movieUrl,
  type MovieIdentifiers,
} from "./movie-identifiers";
import { withoutPoster } from "./posters";

type Generated = {
  description: string;
  poster_url?: string;
  source_url: string;
  provider: string;
};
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
  onPreview,
  onSourceChange,
}: {
  jobId: string;
  imdbId?: string | null;
  sourceUrl?: string;
  backgroundAttempted: boolean;
  backgroundPending: boolean;
  description: string;
  onApply: (text: string, poster?: string) => void;
  disabled: boolean;
  onPendingChange: (pending: boolean) => void;
  onPreview: (text: string | null) => void;
  onSourceChange: (url: string) => void;
}) {
  const query = useQueryClient();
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
  const identifiers = useQuery({
    queryKey: ["movie-ids", jobId, sourceUrl ?? ""],
    queryFn: () => api<MovieIdentifiers>(`/jobs/${jobId}/release/movie-ids`),
    staleTime: 300000,
    retry: false,
  });
  const localIds = movieIdentifiers(imdbId, sourceUrl, description);
  const movieIds: MovieIdentifiers = {
    imdb_id: localIds.imdb_id || identifiers.data?.imdb_id || null,
    tmdb_id: localIds.tmdb_id || identifiers.data?.tmdb_id || null,
    douban_id: localIds.douban_id || identifiers.data?.douban_id || null,
  };
  const generate = useMutation({
    mutationFn: (request: { url: string; original: string }) =>
      api<Generated>(`/jobs/${jobId}/release/description`, {
        url: request.url,
      }),
    onSuccess: (result, request) => {
      result = { ...result, description: withoutPoster(result.description) };
      onSourceChange(result.source_url);
      query.invalidateQueries({ queryKey: ["movie-ids", jobId] });
      // Text entered while the provider was responding always stays intact.
      if (!request.original && !current.current && !disabled) {
        onApply(result.description, result.poster_url);
        onPreview(null);
        setApplied(true);
      } else {
        setCandidate(result);
        onPreview(result.description);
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
    onPreview(null);
    setApplied(false);
    autoAttempted.current = true;
    generate.mutate({ url: url.trim(), original: description });
  }
  return (
    <div className="release-description-generator">
      <h3>{tr("Movie information")}</h3>
      <dl className="movie-platform-ids" aria-label={tr("Movie platform IDs")}>
        {(["imdb", "tmdb", "douban"] as const).map((provider) => {
          const id = movieIds[`${provider}_id`];
          const label =
            provider === "imdb"
              ? "IMDb"
              : provider === "tmdb"
                ? "TMDB"
                : tr("Douban");
          return (
            <div key={provider}>
              <dt>{label} ID</dt>
              <dd>
                {id ? (
                  <a
                    href={movieUrl(provider, id)}
                    target="_blank"
                    rel="noreferrer"
                  >
                    {id} ↗
                  </a>
                ) : (
                  <span className="muted">
                    {identifiers.isPending
                      ? tr("Looking up…")
                      : tr("Unavailable")}
                  </span>
                )}
              </dd>
            </div>
          );
        })}
      </dl>
      {identifiers.error && (
        <p className="muted" role="status">
          {tr(
            "Some movie IDs could not be resolved. Generate a description from a platform link to add its ID.",
          )}
        </p>
      )}
      <p>
        {tr(
          "Generate PT-Gen BBCode from Douban, IMDb or TMDB. The description appears in the PT-Gen description card and stays editable; choose your poster separately.",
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
            onPreview(null);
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
          ? tr("Generating PT-Gen description…")
          : tr("Generate PT-Gen Description")}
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
            "PT-Gen description updated. Review it and save your release details.",
          )}
        </p>
      )}
      {candidate && (
        <div>
          <p>
            {tr(
              "Review the generated text in the PT-Gen description card, then apply it to replace your current text.",
            )}
          </p>
          <div className="actions">
            <button
              type="button"
              disabled={disabled}
              onClick={() => {
                onApply(candidate.description, candidate.poster_url);
                setCandidate(null);
                onPreview(null);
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
              onClick={() => {
                setCandidate(null);
                onPreview(null);
              }}
            >
              {tr("Discard generated description")}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
