import { useEffect, useRef, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { api } from "./api";
import { descriptionPoster, posterKey, selectPoster } from "./posters";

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
      aria-label={`${label}: preview unavailable`}
    >
      Preview unavailable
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
  const current = descriptionPoster(description);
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
    <section className="poster-picker" aria-label="Movie poster selection">
      <h3>Movie poster</h3>
      <p>
        Browse posters for the movie at the current information URL. Your
        selection changes only the leading poster image; the rest of your
        description is preserved.
      </p>
      {current && (
        <div className="poster-current">
          <PosterImage url={current} label="Current movie poster" />
          <span>Current poster</span>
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
        {expanded ? "Hide poster choices" : "Choose poster"}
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
              Find posters at current URL
            </button>
          </div>
          {search.isPending && <p role="status">Finding movie posters…</p>}
          {search.error && (
            <p className="error" role="alert">
              {search.error.message}
            </p>
          )}
          {gallery && (
            <>
              <p className="muted">
                {gallery.posters.length} poster
                {gallery.posters.length === 1 ? "" : "s"} from{" "}
                {gallery.provider === "tmdb"
                  ? "TMDB"
                  : gallery.provider === "douban"
                    ? "Douban"
                    : "IMDb"}
                .{" "}
                <a href={gallery.source_url} target="_blank" rel="noreferrer">
                  Open movie information
                </a>
              </p>
              {!description.trim() && (
                <p role="status">
                  Generate or paste the movie description before choosing a
                  poster.
                </p>
              )}
              {gallery.warnings.map((warning, index) => (
                <p className="attention-text" key={index}>
                  {warning}
                </p>
              ))}
              {!gallery.posters.length && (
                <p role="status">
                  No posters were found at this movie link. Try a Douban or TMDB
                  movie URL.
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
                        aria-label={`Select poster ${index + 1}: ${poster.label}`}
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
                          {selected ? "Selected" : "Use this poster"}
                        </strong>
                      </button>
                      <a
                        href={previewUrl(poster.url)}
                        target="_blank"
                        rel="noreferrer"
                        aria-label={`Open poster ${index + 1} at full size`}
                      >
                        View full size ↗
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
                  Load more posters
                </button>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}
