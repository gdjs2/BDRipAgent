import { useEffect, useState, type CSSProperties } from "react";
import { Icon } from "./Icon";
import { amazonPoster, descriptionPoster } from "./posters";
import type { Job } from "./types";

/** Use an already-selected cover; browsing the library never starts metadata tasks. */
export function FilmArtwork({
  job,
  large = false,
}: {
  job: Job;
  large?: boolean;
}) {
  const description = job.analysis.release_details?.movie_description ?? "";
  const poster = amazonPoster(descriptionPoster(description));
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
