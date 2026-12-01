import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import { amazonPoster } from "./posters";

/** Share the canonical IMDb cover without storing it as a user selection. */
export function useImdbDefaultPoster(
  jobId: string,
  knownPoster = "",
  enabled = true,
) {
  const known = amazonPoster(knownPoster);
  const query = useQuery({
    queryKey: ["imdb-default-poster", jobId],
    queryFn: () =>
      api<{ poster_url: string; imdb_id: string | null }>(
        `/jobs/${jobId}/release/default-poster`,
      ),
    enabled: enabled && !known,
    staleTime: 3600000,
    retry: false,
  });
  return known || amazonPoster(query.data?.poster_url ?? "");
}
