import { t as tr } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "./api";
import {
  amazonPoster,
  descriptionPoster,
  posterKey,
  selectPoster,
} from "./posters";

type Poster = { url: string; thumbnail_url: string; label: string };
type Gallery = {
  posters: Poster[];
  source_url: string;
  provider: string;
  page: number;
  has_more: boolean;
  warnings: string[];
};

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
      alt={tr(label)}
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
    />
  );
}

export function PosterPicker({
  jobId,
  url,
  description,
  onApply,
  disabled,
}: {
  jobId: string;
  url: string;
  description: string;
  onApply: (text: string) => void;
  disabled: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [gallery, setGallery] = useState<Gallery | null>(null);
  const version = useRef(0);
  const currentUrl = useRef(url);
  currentUrl.current = url;
  const saved = amazonPoster(descriptionPoster(description));
  const current = saved || gallery?.posters[0]?.url || "";
  const search = useMutation({
    mutationFn: (request: { url: string; page: number; version: number }) =>
      api<Gallery>(`/jobs/${jobId}/release/posters`, {
        url: request.url,
        page: request.page,
      }),
    onSuccess: (result, request) => {
      if (
        request.version !== version.current ||
        request.url !== currentUrl.current.trim()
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
  useEffect(() => {
    version.current++;
    setGallery(null);
    search.reset();
  }, [url, jobId]);
  function find(page = 0) {
    if (disabled || search.isPending || !url.trim()) return;
    if (page === 0) setGallery(null);
    search.mutate({ url: url.trim(), page, version: ++version.current });
  }
  return (
    <section
      className="poster-picker"
      aria-label={tr("Movie poster selection")}
    >
      <h3>{tr("Movie poster")}</h3>
      <p>
        {tr(
          "Browse IMDb posters hosted on Amazon. Release BBCode uses the IMDb default cover unless you choose another poster here. Your description text is preserved; Douban images are replaced in the release header.",
        )}
      </p>
      {current && (
        <div className="poster-current">
          <PosterImage url={current} label="Current movie poster" />
          <span>
            {saved
              ? tr("Current poster")
              : tr("IMDb default (used automatically)")}
          </span>
        </div>
      )}
      <button
        type="button"
        className="secondary"
        disabled={disabled || !url.trim()}
        aria-expanded={expanded}
        onClick={() => {
          setExpanded(!expanded);
          if (!expanded && !gallery) find();
        }}
      >
        {expanded ? tr("Hide poster choices") : tr("Choose poster")}
      </button>
      {expanded && (
        <>
          <div className="actions">
            <button
              type="button"
              className="secondary"
              disabled={disabled || search.isPending || !url.trim()}
              onClick={() => find()}
            >
              {tr("Find IMDb posters")}
            </button>
          </div>
          {search.isPending && (
            <p role="status">{tr("Finding movie posters…")}</p>
          )}
          {search.error && (
            <p className="error" role="alert">
              {tr(search.error.message)}
            </p>
          )}
          {gallery && (
            <>
              <p className="muted">
                {tr(
                  gallery.posters.length === 1
                    ? "{count} poster"
                    : "{count} posters",
                  { count: gallery.posters.length },
                )}{" "}
                {tr("from IMDb (Amazon).")}{" "}
                <a href={gallery.source_url} target="_blank" rel="noreferrer">
                  {tr("Open movie information")}
                </a>
              </p>
              {!description.trim() && (
                <p role="status">
                  {tr(
                    "Generate or paste the movie description before choosing a poster.",
                  )}
                </p>
              )}
              {gallery.warnings.map((warning, index) => (
                <p className="attention-text" key={index}>
                  {warning}
                </p>
              ))}
              {!gallery.posters.length && (
                <p role="status">
                  {tr(
                    "No Amazon-hosted posters were found for this movie. Check its IMDb entry and try again later.",
                  )}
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
                        aria-label={tr("Select poster {value1}: {value2}", {
                          value1: index + 1,
                          value2: poster.label,
                        })}
                        disabled={disabled || !description.trim()}
                        onClick={() =>
                          onApply(selectPoster(description, poster.url))
                        }
                      >
                        <PosterImage
                          url={poster.thumbnail_url}
                          label={`Poster ${index + 1}: ${poster.label}`}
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
                        aria-label={tr("Open poster {value1} at full size", {
                          value1: index + 1,
                        })}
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
                  className="secondary"
                  disabled={disabled || search.isPending}
                  onClick={() => find(gallery.page + 1)}
                >
                  {tr("Load more posters")}
                </button>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
