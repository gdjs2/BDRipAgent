import { t as tr } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { movieIdentifiers, movieUrl } from "./movie-identifiers";
import { checkedPoster, effectivePoster, posterKey } from "./posters";
import { useImdbDefaultPoster } from "./useImdbDefaultPoster";

type Provider = "imdb" | "douban";
type MovieIds = {
  imdb_id: string | null;
  tmdb_id: string | null;
  douban_id: string | null;
};
type Poster = { url: string; thumbnail_url: string; label: string };
type Gallery = {
  posters: Poster[];
  source_url: string;
  provider: string;
  page: number;
  has_more: boolean;
  warnings: string[];
};

// Douban hotlink protection also applies to links opened at full size.
const previewUrl = (url: string) =>
  `/api/release/poster-image?${new URLSearchParams({ url })}`;

function PosterImage({ url, label }: { url: string; label: string }) {
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [url]);
  return failed ? (
    <span
      className="poster-unavailable"
      role="img"
      aria-label={tr("{value1}: preview unavailable", { value1: label })}
    >
      {tr("Preview unavailable")}
    </span>
  ) : (
    <img
      src={previewUrl(url)}
      alt={label}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
    />
  );
}

function ProviderPosters({
  jobId,
  provider,
  url,
  current,
  onApply,
  disabled,
  resolving,
}: {
  jobId: string;
  provider: Provider;
  url: string;
  current: string;
  onApply: (url: string) => void;
  disabled: boolean;
  resolving: boolean;
}) {
  const name = provider === "imdb" ? "IMDb" : "Douban";
  const [gallery, setGallery] = useState<Gallery | null>(null);
  const version = useRef(0);
  const active = useRef({ jobId, url });
  active.current = { jobId, url };
  const search = useMutation({
    mutationFn: async (request: {
      jobId: string;
      url: string;
      page: number;
      version: number;
    }) => {
      const result = await api<unknown>(
        `/jobs/${request.jobId}/release/posters`,
        {
          url: request.url,
          provider,
          page: request.page,
        },
      );
      if (
        !result ||
        typeof result !== "object" ||
        !("posters" in result) ||
        !Array.isArray(result.posters) ||
        !result.posters.every(
          (poster: unknown): poster is Poster =>
            !!poster &&
            typeof poster === "object" &&
            "url" in poster &&
            typeof poster.url === "string" &&
            "thumbnail_url" in poster &&
            typeof poster.thumbnail_url === "string" &&
            "label" in poster &&
            typeof poster.label === "string",
        ) ||
        !("source_url" in result) ||
        typeof result.source_url !== "string" ||
        !("provider" in result) ||
        typeof result.provider !== "string" ||
        !("page" in result) ||
        typeof result.page !== "number" ||
        !Number.isInteger(result.page) ||
        result.page < 0 ||
        !("has_more" in result) ||
        typeof result.has_more !== "boolean"
      )
        throw new Error("The poster provider returned an invalid gallery.");
      return {
        ...result,
        warnings:
          "warnings" in result && Array.isArray(result.warnings)
            ? result.warnings.filter(
                (warning: unknown): warning is string =>
                  typeof warning === "string",
              )
            : [],
      } as Gallery;
    },
    onSuccess: (result, request) => {
      if (
        request.version !== version.current ||
        request.url !== active.current.url ||
        request.jobId !== active.current.jobId
      )
        return;
      setGallery((previous) => ({
        ...result,
        posters: [
          ...new Map(
            [
              ...(request.page > 0 ? previous?.posters || [] : []),
              ...result.posters,
            ].map((poster) => [posterKey(poster.url), poster]),
          ).values(),
        ],
      }));
    },
  });
  const mutate = search.mutate;
  const reset = search.reset;
  useEffect(() => {
    version.current++;
    setGallery(null);
    reset();
    if (!url || resolving) return;
    mutate({ jobId, url, page: 0, version: version.current });
  }, [jobId, url, resolving, mutate, reset]);

  function find(page = 0) {
    if (disabled || search.isPending || !url) return;
    mutate({ jobId, url, page, version: ++version.current });
  }
  return (
    <section
      className="poster-provider"
      aria-label={tr("{provider} posters", { provider: name })}
    >
      <div className="poster-provider-heading">
        <div>
          <h4>{tr("{provider} posters", { provider: name })}</h4>
          <p className="muted">
            {provider === "imdb"
              ? tr("Original covers hosted by Amazon")
              : tr("Douban movie poster gallery")}
          </p>
        </div>
        <button
          type="button"
          className="secondary"
          disabled={disabled || search.isPending || !url || resolving}
          onClick={() => find()}
        >
          {search.error ? tr("Try again") : tr("Refresh")}
        </button>
      </div>
      {(resolving || search.isPending) && (
        <p className="poster-provider-status" role="status">
          {tr("Finding {provider} posters…", { provider: name })}
        </p>
      )}
      {!resolving && !url && (
        <p className="poster-provider-status" role="status">
          {tr("Add a movie information URL to find posters.")}
        </p>
      )}
      {search.error && (
        <p className="error" role="alert">
          {tr(search.error.message)}
        </p>
      )}
      {gallery && (
        <>
          <div className="poster-provider-summary">
            <span className="muted">
              {tr(
                gallery.posters.length === 1
                  ? "{count} poster"
                  : "{count} posters",
                { count: gallery.posters.length },
              )}
            </span>
            <a href={gallery.source_url} target="_blank" rel="noreferrer">
              {tr("Open {provider} gallery ↗", { provider: name })}
            </a>
          </div>
          {gallery.warnings.map((warning, index) => (
            <p className="attention-text" key={index}>
              {warning}
            </p>
          ))}
          {!gallery.posters.length && (
            <p className="poster-provider-status" role="status">
              {tr("No posters were found on {provider}.", { provider: name })}
            </p>
          )}
          <div className="poster-grid">
            {gallery.posters.map((poster, index) => {
              const selected =
                !!current && posterKey(current) === posterKey(poster.url);
              return (
                <article
                  key={posterKey(poster.url)}
                  className={`poster-card ${selected ? "selected" : ""}`}
                >
                  <button
                    type="button"
                    aria-pressed={selected}
                    aria-label={tr(
                      "Select {provider} poster {number}: {label}",
                      {
                        provider: name,
                        number: index + 1,
                        label: poster.label,
                      },
                    )}
                    disabled={disabled}
                    onClick={() => onApply(poster.url)}
                  >
                    <PosterImage
                      url={poster.thumbnail_url || poster.url}
                      label={poster.label}
                    />
                    <span>{poster.label}</span>
                    <strong>
                      {selected ? tr("Selected") : tr("Use this poster")}
                    </strong>
                  </button>
                  <a
                    href={previewUrl(poster.url)}
                    target="_blank"
                    rel="noreferrer"
                    aria-label={tr(
                      "Open {provider} poster {number} at full size",
                      { provider: name, number: index + 1 },
                    )}
                  >
                    {tr("View full size ↗")}
                  </a>
                </article>
              );
            })}
          </div>
          {gallery.has_more && (
            <button
              type="button"
              className="secondary poster-load-more"
              disabled={disabled || search.isPending}
              onClick={() => find(gallery.page + 1)}
            >
              {tr("Load more {provider} posters", { provider: name })}
            </button>
          )}
        </>
      )}
    </section>
  );
}

export function PosterPicker({
  jobId,
  imdbId,
  defaultPosterUrl,
  sourceUrl,
  description,
  posterUrl,
  onApply,
  disabled,
}: {
  jobId: string;
  imdbId?: string | null;
  defaultPosterUrl?: string;
  sourceUrl?: string;
  description: string;
  posterUrl: string;
  onApply: (url: string) => void;
  disabled: boolean;
}) {
  const identifiers = useQuery({
    queryKey: ["movie-ids", jobId, sourceUrl ?? ""],
    queryFn: () => api<MovieIds>(`/jobs/${jobId}/release/movie-ids`),
    staleTime: 30000,
  });
  const local = movieIdentifiers(imdbId, sourceUrl, description);
  const ids = {
    imdb_id: local.imdb_id || identifiers.data?.imdb_id,
    douban_id: local.douban_id || identifiers.data?.douban_id,
  };
  const fallback =
    sourceUrl || (imdbId ? `https://www.imdb.com/title/${imdbId}/` : "");
  const selected = checkedPoster(posterUrl);
  const imdbDefault = useImdbDefaultPoster(jobId, defaultPosterUrl);
  const current = effectivePoster(selected, imdbDefault);
  return (
    <section
      className="poster-picker"
      aria-label={tr("Movie poster selection")}
    >
      <div className="poster-picker-heading">
        <div>
          <h3>{tr("Movie posters")}</h3>
          <p>
            {tr(
              "IMDb supplies the default poster for the system and the BBCode header. Choose another IMDb or Douban poster to override it, then save your release details.",
            )}
          </p>
        </div>
        {current && (
          <div className="poster-current">
            <a
              href={previewUrl(current)}
              target="_blank"
              rel="noreferrer"
              aria-label={tr("View current poster at full size")}
            >
              <PosterImage url={current} label={tr("Current movie poster")} />
            </a>
            <span>{selected ? tr("Current poster") : tr("IMDb default")}</span>
            {selected && (
              <button
                type="button"
                className="secondary"
                disabled={disabled}
                onClick={() => onApply("")}
              >
                {tr("Use IMDb default")}
              </button>
            )}
          </div>
        )}
      </div>
      <div className="poster-providers">
        {(["imdb", "douban"] as const).map((provider) => (
          <ProviderPosters
            key={provider}
            jobId={jobId}
            provider={provider}
            url={
              (ids[`${provider}_id`]
                ? movieUrl(provider, ids[`${provider}_id`]!)
                : "") || fallback
            }
            current={current}
            onApply={onApply}
            disabled={disabled}
            resolving={identifiers.isPending && !ids[`${provider}_id`]}
          />
        ))}
      </div>
    </section>
  );
}
