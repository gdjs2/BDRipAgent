import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "./api";
import { DoubanConnection } from "./DoubanConnection";

type Settings = { generate_artifact_archives: boolean };

export function useSystemSettings(enabled = true) {
  return useQuery({
    queryKey: ["system-settings"],
    queryFn: () => api<Settings>("/system/settings"),
    refetchInterval: 5000,
    enabled,
  });
}

export function SystemSettings() {
  const query = useQueryClient();
  const { data, error } = useSystemSettings();
  const [choice, setChoice] = useState<boolean | null>(null);
  const change = useMutation({
    mutationFn: (enabled: boolean) =>
      api<Settings>(
        "/system/settings",
        { generate_artifact_archives: enabled },
        "PATCH",
      ),
    onSuccess: (result) => {
      query.setQueryData(["system-settings"], result);
      query.invalidateQueries({ queryKey: ["job"] });
      query.invalidateQueries({ queryKey: ["queue"] });
    },
    onSettled: () => setChoice(null),
  });
  return (
    <>
      <header>
        <div>
          <div className="eyebrow">APPLICATION PREFERENCES</div>
          <h1>System settings</h1>
          <p>Settings apply to all jobs and are saved across restarts.</p>
        </div>
      </header>
      {(error || change.error) && (
        <p className="error" role="alert">
          {(error || change.error)?.message}
        </p>
      )}
      <DoubanConnection />
      <section>
        <h2>Artifact downloads</h2>
        <label className="checkbox">
          <input
            type="checkbox"
            checked={choice ?? data?.generate_artifact_archives ?? false}
            disabled={!data || change.isPending}
            aria-describedby="artifact-zip-description"
            onChange={(event) => {
              setChoice(event.target.checked);
              change.mutate(event.target.checked);
            }}
          />
          Generate artifact ZIP downloads automatically
        </label>
        <p id="artifact-zip-description">
          Off by default. When enabled, prepare a ZIP of each completed release
          folder, including existing releases. Videos are stored without
          recompression, so each ZIP needs about as much extra storage as the
          release itself.
        </p>
        <p>
          Turning this off stops queued and active ZIP preparation. Existing
          ZIPs and individual artifact downloads remain available.
        </p>
        <p role="status">
          {change.isPending
            ? "Saving…"
            : data
              ? `Automatic ZIP generation is ${data.generate_artifact_archives ? "on" : "off"}.`
              : "Loading settings…"}
        </p>
      </section>
    </>
  );
}
