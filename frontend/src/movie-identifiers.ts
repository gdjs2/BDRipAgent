export type MovieProvider = "imdb" | "tmdb" | "douban";
export type MovieIdentifiers = {
  imdb_id: string | null;
  tmdb_id: string | null;
  douban_id: string | null;
};

export function movieUrl(provider: MovieProvider, id: string): string {
  if (provider === "imdb") return `https://www.imdb.com/title/${id}/`;
  if (provider === "douban") return `https://movie.douban.com/subject/${id}/`;
  return `https://www.themoviedb.org/movie/${id}`;
}

/** Only explicit platform links identify a film; titles and search ranks do not. */
export function movieIdentifiers(
  imdbId?: string | null,
  sourceUrl?: string,
  description = "",
): MovieIdentifiers {
  const found: Record<MovieProvider, Set<string>> = {
    imdb: new Set(),
    tmdb: new Set(),
    douban: new Set(),
  };
  const anchor =
    imdbId && /^tt\d{7,10}$/i.test(imdbId) ? imdbId.toLowerCase() : null;
  const textAnchor = new Set(
    [
      ...description.matchAll(
        /https?:\/\/(?:www\.)?imdb\.com\/title\/(tt\d{7,10})(?:\/|(?=[\s\[\]<>]|$))/gi,
      ),
    ].map((match) => match[1].toLowerCase()),
  );
  const anchored = !anchor || (textAnchor.size === 1 && textAnchor.has(anchor));
  for (const value of [
    sourceUrl ?? "",
    ...(anchored ? (description.match(/https?:\/\/[^\s\[\]<>]+/g) ?? []) : []),
  ]) {
    try {
      const url = new URL(value);
      if (url.username || url.password || url.port) continue;
      const host = url.hostname.replace(/^www\./, "");
      const provider =
        host === "imdb.com"
          ? "imdb"
          : host === "themoviedb.org"
            ? "tmdb"
            : host === "movie.douban.com"
              ? "douban"
              : null;
      if (!provider) continue;
      const pattern =
        provider === "imdb"
          ? /^\/title\/(tt\d{7,10})\/?$/i
          : provider === "douban"
            ? /^\/subject\/(\d{1,12})\/?$/
            : /^\/movie\/(\d{1,12})(?:-[^/]*)?\/?$/;
      const match = url.pathname.match(pattern);
      if (match) found[provider].add(match[1].toLowerCase());
    } catch {
      /* Unrecognized text is never promoted to a provider link. */
    }
  }
  const one = (provider: MovieProvider) =>
    found[provider].size === 1 ? [...found[provider]][0] : null;
  return {
    imdb_id: anchor || one("imdb"),
    tmdb_id: one("tmdb"),
    douban_id: one("douban"),
  };
}
