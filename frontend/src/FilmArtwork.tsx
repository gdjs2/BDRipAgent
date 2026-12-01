import { useEffect, useState, type CSSProperties } from "react";
import { Icon } from "./Icon";
import {
  amazonPoster,
  checkedPoster,
  descriptionPoster,
  effectivePoster,
} from "./posters";
import { useImdbDefaultPoster } from "./useImdbDefaultPoster";
import type { Job } from "./types";

/** Use an already-selected cover; browsing the library never starts metadata tasks. */
export function FilmArtwork({
  job,
  large = false,
}: {
  job: Job;
  large?: boolean;
}) {
  const details = job.analysis.release_details;
  const selected =
    details?.poster_url !== undefined
      ? checkedPoster(details.poster_url)
      : amazonPoster(descriptionPoster(details?.movie_description ?? ""));
  const imdbDefault = useImdbDefaultPoster(
    job.id,
    job.imdb_metadata?.poster_url,
    !selected,
  );
  const poster = effectivePoster(selected, imdbDefault);
  const [failed, setFailed] = useState(false);
  useEffect(() => setFailed(false), [poster]);
  const hue = Array.from(job.title).reduce(
    (hash, char) => (hash * 31 + char.codePointAt(0)!) % 360,
    0,
  );
  return (
    <div
      className={`film-artwork ${large ? "large" : ""}`}
      style={{ "--film-hue": hue } as CSSProperties}
      aria-hidden="true"
    >
      {poster && !failed ? (
        <img
          src={`/api/release/poster-image?${new URLSearchParams({ url: poster })}`}
          alt=""
          loading="lazy"
          referrerPolicy="no-referrer"
          onError={() => setFailed(true)}
        />
      ) : (
        <>
          <span className="film-artwork-orb" />
          <Icon name="film" size={large ? 30 : 19} />
          <span className="film-artwork-year">{job.year || ""}</span>
        </>
      )}
    </div>
  );
}
