import { t as tr, locale } from "./i18n";
import { VideoQuality } from "./VideoQuality";
import { Incoming } from "./Incoming";
import { SystemSettings, useSystemSettings } from "./SystemSettings";
import {
  categoryLabels,
  categoryProfiles,
  profileCategories,
  profileCategory,
  selectedProfile,
  type ProfileCategory,
} from "./profile-defaults";
import { UHDEncoding } from "./UHDEncoding";
import { AgentLive } from "./AgentLive";
import { AgentPrompts } from "./AgentPrompts";
import { EncoderSummary } from "./EncoderSummary";
import { JobStatus } from "./JobStatus";
import { MovieTitlePicker } from "./MovieTitlePicker";
import { CpuMonitor } from "./CpuMonitor";
import { taskProgress } from "./task-progress";
import { Tracks } from "./Tracks";
import { automaticLogTask, failedTasks, taskPage } from "./job-status";
import {
  filterLibrary,
  groupLibrary,
  needsInput,
  type LibraryFilter,
} from "./library";
import { Artifacts } from "./Artifacts";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import {
  QueryClient,
  QueryClientProvider,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  BrowserRouter,
  Navigate,
  Link,
  NavLink,
  Route,
  Routes,
  useNavigate,
  useLocation,
  useParams,
  useSearchParams,
} from "react-router-dom";
import { EncodingConfiguration } from "./EncodingConfiguration";
import { useBitrateInput } from "./useBitrateInput";
import { EncodeTargetEditor } from "./EncodeTargetEditor";
import { editableEncodingTask } from "./encoding-configuration";
import { EncodingPauseButton } from "./EncodingPauseButton";
import { encodingPauseState } from "./encoding-pause";
import { AgentTranscript } from "./AgentTranscript";
import { BitrateCurve } from "./BitrateCurve";
import { CRFProgress } from "./CRFProgress";
import { QueuePage, QueueSummary } from "./Queue";
import { RemoveJob } from "./RemoveJob";
import { Release } from "./Release";
import { ScreenshotGallery } from "./ScreenshotGallery";
import { ApiError, api, clock, isConnectionError, readable, size } from "./api";
import type { Config, IMDbMovie, Job, RateControl, Task } from "./types";
import { AppShell } from "./AppShell";
import { FilmArtwork } from "./FilmArtwork";
import { Icon } from "./Icon";
import { PreferencesControls } from "./PreferencesControls";
import { usePreferences } from "./usePreferences";
import "./style.css";
import "./studio.css";
import "./workspace.css";
import { WorkspaceUtility } from "./WorkspaceUtility";
import {
  workspacePage,
  videoHasStarted,
  progressMetrics,
} from "./workspace-model";

const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: true } },
});
const ErrorBox = ({ error }: { error: Error | null }) =>
  error ? (
    <div className="error" role="alert">
      {tr(error.message)}
    </div>
  ) : null;
const Badge = ({ children }: { children: string }) => (
  <span className={`badge ${children.toLowerCase()}`}>
    {tr(readable(children))}
  </span>
);

function App() {
  usePreferences();
  const [expired, setExpired] = useState(false);
  const config = useQuery({
    queryKey: ["config"],
    queryFn: () => api<Config>("/config"),
    enabled: !expired,
    refetchInterval: (query) =>
      isConnectionError(query.state.error) ? 5000 : false,
  });
  useEffect(() => {
    const listener = () => setExpired(true);
    window.addEventListener("session-expired", listener);
    return () => window.removeEventListener("session-expired", listener);
  }, []);
  if (
    expired ||
    (config.error instanceof ApiError && config.error.status === 401)
  )
    return (
      <Login
        onLogin={() => {
          setExpired(false);
          client.resetQueries();
        }}
      />
    );
  if (!config.data && config.error)
    return (
      <div className="login">
        <PreferencesControls />
        <h1>{tr("Connection interrupted")}</h1>
        <ErrorBox error={config.error} />
        <button disabled={config.isFetching} onClick={() => config.refetch()}>
          {config.isFetching ? tr("Reconnecting…") : tr("Reconnect")}
        </button>
      </div>
    );
  if (!config.data)
    return <div className="loading">{tr("Connecting to BDRip Agent…")}</div>;
  return (
    <>
      <AppShell
        onSignOut={() =>
          api("/session", undefined, "DELETE").then(() => {
            client.clear();
            setExpired(true);
          })
        }
      >
        <ErrorBox error={config.error} />
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/new" element={<NewJob config={config.data} />} />
          <Route path="/incoming" element={<Incoming />} />
          <Route path="/queue" element={<QueuePage />} />
          <Route
            path="/system"
            element={<SystemSettings config={config.data} />}
          />
          <Route path="/agent" element={<AgentLive />} />
          <Route path="/agent/prompts" element={<AgentPrompts />} />
          <Route
            path="/jobs/:id/*"
            element={<JobPage config={config.data} />}
          />
        </Routes>
      </AppShell>
      <CpuMonitor />
    </>
  );
}

function Login({ onLogin }: { onLogin: () => void }) {
  const [token, setToken] = useState("");
  const login = useMutation({
    mutationFn: () => api("/session", { token }),
    onSuccess: onLogin,
  });
  return (
    <div className="login">
      <div className="login-brand">
        <span className="brand-icon">
          <Icon name="film" size={24} />
        </span>
        <span>BDRip Agent</span>
      </div>
      <div className="eyebrow">{tr("BDRIP AGENT")}</div>
      <h1>{tr("Your encoding workspace.")}</h1>
      <p>{tr("Enter the access token configured for this server.")}</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          login.mutate();
        }}
      >
        <label>
          {tr("Access token")}
          <input
            autoFocus
            type="password"
            required
            value={token}
            onChange={(e) => setToken(e.target.value)}
            autoComplete="current-password"
          />
        </label>
        <button disabled={login.isPending}>{tr("Open workspace →")}</button>
        <ErrorBox error={login.error} />
      </form>
      <PreferencesControls />
    </div>
  );
}

function Dashboard() {
  const [params, setParams] = useSearchParams();
  const text = params.get("q") ?? "";
  const selectedFilter = params.get("filter") ?? "all";
  const filter: LibraryFilter = [
    "all",
    "input",
    "active",
    "complete",
    "failed",
  ].includes(selectedFilter)
    ? (selectedFilter as LibraryFilter)
    : "all";
  function updateFilter(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (value && !(key === "filter" && value === "all")) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  }
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<Job[]>("/jobs"),
    refetchInterval: 5000,
  });
  const data = jobs.data ?? [];
  const waiting = data.filter(needsInput);
  const failed = data.flatMap(failedTasks);
  const visible = filterLibrary(data, text, filter);
  return (
    <>
      <header>
        <div>
          <div className="eyebrow">{tr("MOVIE ENCODING AUTOMATION")}</div>
          <h1>{tr("Movie library")}</h1>
          <p>{tr("Your movies, encodes, and next decisions.")}</p>
        </div>
        <Link className="button" to="/new">
          <Icon name="plus" />
          {tr("New movie job")}
        </Link>
      </header>
      <div className="stats" aria-label={tr("Library summary")}>
        {[
          ["Active jobs", data.filter((j) => j.state !== "COMPLETE").length],
          ["Waiting for input", waiting.length],
          ["Completed", data.filter((j) => j.state === "COMPLETE").length],
          ["Failed tasks", failed.length],
        ].map(([label, count]) => (
          <div
            className={`stat ${["Waiting for input", "Failed tasks"].includes(String(label)) && Number(count) > 0 ? "needs-input" : ""}`}
            key={label}
          >
            <span>{tr(label)}</span>
            <strong>{count}</strong>
          </div>
        ))}
      </div>
      <ErrorBox error={jobs.error} />
      <QueueSummary />
      <section>
        <div className="section-heading">
          <h2>{tr("Movie jobs")}</h2>
          <span>
            {visible.length} {tr("of ")}
            {data.length} {tr("encodes")}
          </span>
        </div>
        <div className="library-toolbar">
          <label>
            {tr("Search library")}
            <input
              type="search"
              value={text}
              placeholder={tr("Movie, year, source or profile")}
              onChange={(event) => updateFilter("q", event.target.value)}
            />
          </label>
          <div
            className="library-filters"
            role="group"
            aria-label={tr("Library status")}
          >
            {(
              [
                ["all", "All"],
                ["input", "Needs input"],
                ["active", "In progress"],
                ["complete", "Completed"],
                ["failed", "Needs attention"],
              ] as [LibraryFilter, string][]
            ).map(([value, label]) => (
              <button
                type="button"
                key={value}
                className={filter === value ? "" : "secondary"}
                aria-pressed={filter === value}
                onClick={() => updateFilter("filter", value)}
              >
                {tr(label)}
              </button>
            ))}
          </div>
        </div>
        {data.length === 0 ? (
          <Empty title={tr("Your first encode starts here")}>
            {tr(
              "Copy a completed MKV into your incoming folder, then create a job.",
            )}
          </Empty>
        ) : (
          groupLibrary(visible).map((group) => (
            <LibraryFilm key={group[0].id} jobs={group} />
          ))
        )}
        {data.length > 0 && visible.length === 0 && (
          <div className="empty">
            <h3>{tr("No matching movies")}</h3>
            <p>{tr("Try another search or status filter.")}</p>
            <button
              className="secondary"
              onClick={() => setParams({}, { replace: true })}
            >
              {tr("Clear filters")}
            </button>
          </div>
        )}
      </section>
    </>
  );
}

function LibraryFilm({ jobs }: { jobs: Job[] }) {
  const [selected, setSelected] = useState(jobs[0].id);
  const job = jobs.find((item) => item.id === selected) ?? jobs[0];
  const attention = jobs.filter(
    (item) => needsInput(item) || failedTasks(item).length > 0,
  );
  return (
    <article className="library-film">
      <FilmArtwork job={job} />
      <div className="library-film-main">
        <Link to={`/jobs/${job.id}`}>
          <h3>
            {job.title} {job.year && <span className="muted">{job.year}</span>}
          </h3>
        </Link>
        <p>
          {job.analysis.video
            ? `${job.analysis.video.width} × ${job.analysis.video.height}`
            : tr("Source analysis pending")}{" "}
          ·{" "}
          {tr(jobs.length === 1 ? "{count} encode" : "{count} variants", {
            count: jobs.length,
          })}
        </p>
        {attention.length > 0 && (
          <span className="library-film-attention">
            {tr("{count} variant(s) need attention", {
              count: attention.length,
            })}
          </span>
        )}
      </div>
      <div className="library-film-variant">
        <div className="library-variant-picker">
          {jobs.length > 1 ? (
            <>
              <label htmlFor={`variant-${jobs[0].id}`}>
                {tr("Encoding variant")}
              </label>
              <select
                id={`variant-${jobs[0].id}`}
                value={job.id}
                onChange={(event) => setSelected(event.target.value)}
              >
                {jobs.map((item, index) => (
                  <option key={item.id} value={item.id}>
                    {item.analysis_profile}
                    {jobs.filter(
                      (variant) =>
                        variant.analysis_profile === item.analysis_profile,
                    ).length > 1
                      ? ` (${index + 1})`
                      : ""}
                  </option>
                ))}
              </select>
            </>
          ) : (
            <>
              <span className="library-variant-label">
                {tr("Encoding variant")}
              </span>
              <strong className="library-variant-value">
                {job.analysis_profile}
              </strong>
            </>
          )}
        </div>
        <div className="library-variant-status">
          <span className="library-variant-label">{tr("Status")}</span>
          <JobStatus job={job} />
        </div>
      </div>
      <Link className="button secondary" to={`/jobs/${job.id}`}>
        {tr("Open workspace")} ↗
      </Link>
      <RemoveJob job={job} />
    </article>
  );
}

function Empty({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="empty">
      <div>◫</div>
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}
function latestTask(job: Job) {
  return [...job.tasks].sort((a, b) =>
    b.created_at.localeCompare(a.created_at),
  )[0];
}

function NewJob({ config }: { config: Config }) {
  const [params] = useSearchParams();
  const sources = useQuery({
    queryKey: ["sources"],
    queryFn: () => api<{ path: string; size: number }[]>("/sources"),
    refetchInterval: 10000,
  });
  const [source, setSource] = useState(params.get("source") ?? ""),
    [title, setTitle] = useState(""),
    [year, setYear] = useState("");
  const settings = useSystemSettings();
  const [category, setCategory] = useState<ProfileCategory>(() =>
    categoryProfiles(config.profiles, "x265_1080p").length
      ? "x265_1080p"
      : (profileCategories.find(
          (key) => categoryProfiles(config.profiles, key).length,
        ) ?? "x265_1080p"),
  );
  const [choices, setChoices] = useState<
    Partial<Record<ProfileCategory, string>>
  >({});
  const profile = selectedProfile(
    config.profiles,
    settings.data,
    choices,
    category,
  );
  const otherCategory = category === "x264_1080p" ? "x265_1080p" : "x264_1080p";
  const secondProfile = selectedProfile(
    config.profiles,
    settings.data,
    choices,
    otherCategory,
  );
  const canPair =
    category !== "x265_uhd" &&
    categoryProfiles(config.profiles, otherCategory).length > 0;
  const [pairRequested, setPaired] = useState(true);
  const paired = pairRequested && canPair;
  function chooseProfile(name: string) {
    const next = profileCategory(config.profiles[name]);
    if (!next) return;
    setCategory(next);
    setChoices((current) => ({ ...current, [next]: name }));
    if (next === "x265_uhd") setPaired(false);
  }
  const [audioRounds, setAudioRounds] = useState(
    config.audio_review?.max_rounds ?? 6,
  );
  const [findSubtitles, setFindSubtitles] = useState(false);
  const [rerip, setRerip] = useState(false);
  const [originalLanguages, setOriginalLanguages] = useState("");
  const [imdbId, setImdbId] = useState("");
  const [movie, setMovie] = useState<IMDbMovie | null>(null);
  const [policy, setPolicy] = useState(config.screenshots);
  const navigate = useNavigate();
  const lookup = useMutation({
    mutationFn: () =>
      api<IMDbMovie>(
        `/metadata/imdb?imdb_id=${encodeURIComponent(imdbId.trim())}`,
      ),
    onSuccess: (result) => {
      setMovie(result);
      setTitle(result.title);
      setYear(String(result.year));
    },
  });
  const imdbActive = imdbId.trim().length > 0;
  const previewCodecs = paired
    ? [config.profiles[profile]?.codec, config.profiles[secondProfile]?.codec]
    : [config.profiles[profile]?.codec];
  const previewInput = JSON.stringify({
    title,
    codecs: previewCodecs.filter(Boolean),
    year: Number(year),
    resolution_class:
      config.profiles[profile]?.workflow === "uhd" ? "2160p" : "1080p",
    rerip,
  });
  const [debouncedPreview, setDebouncedPreview] = useState(previewInput);
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedPreview(previewInput), 250);
    return () => clearTimeout(timer);
  }, [previewInput]);
  const previewReady =
    previewInput === debouncedPreview &&
    !!profile &&
    !!title.trim() &&
    Number.isInteger(Number(year)) &&
    Number(year) >= 1880 &&
    Number(year) <= 2200;
  const filenamePreview = useQuery({
    queryKey: ["release-name-preview", debouncedPreview],
    queryFn: () =>
      api<{ filenames: Record<string, string> }>(
        "/metadata/release-names",
        JSON.parse(debouncedPreview),
      ),
    enabled: previewReady,
    staleTime: Infinity,
    retry: false,
  });
  const create = useMutation({
    mutationFn: () =>
      api<Job | Job[]>(paired ? "/jobs/pair" : "/jobs", {
        source_path: source,
        rerip,
        title,
        year: Number(year),
        ...(imdbActive && movie ? { imdb_id: movie.imdb_id } : {}),
        ...(paired ? { second_profile: secondProfile } : {}),
        analysis_profile: profile,
        screenshot_policy: policy,
        audio_review_max_rounds: audioRounds,
        subtitle_discovery: {
          enabled: findSubtitles,
          original_languages: originalLanguages.split(/[,\s]+/).filter(Boolean),
        },
      }),
    onSuccess: (result) =>
      navigate(Array.isArray(result) ? "/" : `/jobs/${result.id}`),
  });
  function choose(path: string) {
    setSource(path);
    if (!imdbActive)
      setTitle(
        path
          .split("/")
          .pop()!
          .replace(/\.mkv$/i, "")
          .replaceAll(".", " "),
      );
  }
  return (
    <>
      <header>
        <div>
          <div className="eyebrow">{tr("START A WORKFLOW")}</div>
          <h1>{tr("New movie job")}</h1>
          <p>
            {tr(
              "Select an incoming MKV. Source analysis starts automatically.",
            )}
          </p>
        </div>
      </header>
      <div className="two-column">
        <section>
          <h2>{tr("Incoming sources")}</h2>
          <p className="muted">
            {tr("Files transferred with the .partial → .mkv rename protocol.")}
          </p>
          <ErrorBox error={sources.error} />
          {sources.data?.length === 0 && (
            <Empty title={tr("No incoming movies")}>
              {tr("Add an MKV to your configured incoming folder.")}
            </Empty>
          )}
          {sources.data?.map((s) => (
            <button
              key={s.path}
              className={`source-choice ${source === s.path ? "selected" : ""}`}
              onClick={() => choose(s.path)}
            >
              <span>▤ &nbsp; {s.path}</span>
              <small>{size(s.size)}</small>
            </button>
          ))}
        </section>
        <section>
          <h2>{tr("Job configuration")}</h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              if (
                !settings.data ||
                !profile ||
                (paired && !secondProfile) ||
                lookup.isPending ||
                (imdbActive && !movie)
              )
                return;
              create.mutate();
            }}
          >
            <label>
              {tr("IMDb ID or URL")}
              <input
                value={imdbId}
                placeholder={tr(
                  "tt0133093 or https://www.imdb.com/title/tt0133093/",
                )}
                disabled={lookup.isPending || create.isPending}
                onChange={(e) => {
                  setImdbId(e.target.value);
                  setMovie(null);
                  setTitle("");
                  setYear("");
                  lookup.reset();
                  create.reset();
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && imdbActive) {
                    e.preventDefault();
                    setMovie(null);
                    lookup.mutate();
                  }
                }}
              />
            </label>
            <button
              type="button"
              disabled={!imdbActive || lookup.isPending || create.isPending}
              onClick={() => {
                setMovie(null);
                lookup.mutate();
              }}
            >
              {lookup.isPending ? tr("Looking up IMDb…") : tr("Look up IMDb")}
            </button>
            <p className="muted">
              {tr(
                "Look up a movie to fill its title, year and release filenames. Leave IMDb ID empty to enter them manually.",
              )}
            </p>
            <ErrorBox error={lookup.error} />
            <label>
              {tr("Movie title")}
              {movie && movie.title_options.length > 1 ? (
                <select
                  aria-label={tr("Movie title")}
                  value={title}
                  disabled={create.isPending}
                  onChange={(e) => setTitle(e.target.value)}
                >
                  {movie.title_options.map((option) => (
                    <option key={option.title} value={option.title}>
                      {option.title}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  aria-label={tr("Movie title")}
                  required
                  value={title}
                  readOnly={imdbActive}
                  onChange={(e) => setTitle(e.target.value)}
                />
              )}
            </label>
            <label>
              {tr("Release year")}
              <input
                required
                type="number"
                min="1880"
                max="2200"
                value={year}
                readOnly={imdbActive}
                placeholder="2026"
                onChange={(e) => setYear(e.target.value)}
              />
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={rerip}
                disabled={create.isPending}
                onChange={(event) => setRerip(event.target.checked)}
              />
              {tr("ReRIP")}
            </label>
            <p className="muted">
              {tr(
                "Add RERIP after the year in this new release's name. Encoding settings stay unchanged.",
              )}
            </p>
            {previewReady && filenamePreview.data && (
              <div className="movie-preview" aria-live="polite">
                {movie && (
                  <a href={movie.url} target="_blank" rel="noreferrer">
                    {movie.imdb_id} {tr("· View on IMDb ↗")}
                  </a>
                )}
                <p>{tr(paired ? "Release filenames" : "Release filename")}</p>
                {previewCodecs.map((codec) => (
                  <code key={codec}>
                    {filenamePreview.data.filenames[codec]}
                  </code>
                ))}
                <small>
                  {tr(
                    config.profiles[profile]?.workflow === "uhd"
                      ? "Audio and HDR tags are finalized after source analysis and track selection."
                      : "The audio tag is finalized after track selection.",
                  )}
                </small>
              </div>
            )}
            {previewReady && <ErrorBox error={filenamePreview.error} />}
            <ErrorBox error={settings.error} />
            <label>
              {tr("Encoding category")}
              <select
                aria-label={tr("Encoding category")}
                value={category}
                onChange={(event) => {
                  const next = event.target.value as ProfileCategory;
                  setCategory(next);
                  if (next === "x265_uhd") setPaired(false);
                }}
              >
                {profileCategories.map((key) => (
                  <option
                    key={key}
                    value={key}
                    disabled={!categoryProfiles(config.profiles, key).length}
                  >
                    {categoryLabels[key]}
                  </option>
                ))}
              </select>
            </label>
            {settings.data && (!profile || (paired && !secondProfile)) && (
              <p className="error" role="alert">
                {tr(
                  "A default profile is unavailable. Choose a profile below or update System settings.",
                )}
              </p>
            )}
            <label>
              {tr("Analysis & encode profile")}
              <select
                aria-label={tr("Analysis & encode profile")}
                value={profile}
                onChange={(e) => chooseProfile(e.target.value)}
              >
                {!profile && (
                  <option value="">{tr("Choose a profile…")}</option>
                )}
                {Object.entries(config.profiles).map(([name, p]) => (
                  <option key={name} value={name}>
                    {name} · {p.bit_depth}
                    {tr("-bit ·")} {p.preset || tr("choose settings per job")}
                  </option>
                ))}
              </select>
            </label>
            <label className="track">
              <input
                type="checkbox"
                checked={paired}
                disabled={!canPair}
                onChange={(e) => setPaired(e.target.checked)}
              />
              {tr("Create both x264 and x265 encodes")}
            </label>
            {paired && (
              <label>
                {tr("Second encode profile")}
                <select
                  aria-label={tr("Second encode profile")}
                  value={secondProfile}
                  onChange={(e) =>
                    setChoices((current) => ({
                      ...current,
                      [otherCategory]: e.target.value,
                    }))
                  }
                >
                  {!secondProfile && (
                    <option value="">{tr("Choose a profile…")}</option>
                  )}
                  {Object.entries(config.profiles)
                    .filter(([, p]) => profileCategory(p) === otherCategory)
                    .map(([name, p]) => (
                      <option key={name} value={name}>
                        {name} · {p.bit_depth}
                        {tr("-bit · ")}
                        {p.preset}
                      </option>
                    ))}
                </select>
              </label>
            )}
            <p className="muted">
              {tr(
                "WiKi filenames use the movie title, year, codec and selected audio. The MKV title is Movie Name (Year). Each encode has seven comparison frames, spaced at least ",
              )}
              {policy.min_spacing_seconds}{" "}
              {tr("seconds from the other encode's frames.")}
            </p>
            <fieldset className="subtitle-discovery-options">
              <legend>{tr("Missing subtitles")}</legend>
              <label className="track">
                <input
                  type="checkbox"
                  checked={findSubtitles}
                  onChange={(e) => setFindSubtitles(e.target.checked)}
                />
                {tr("Find missing subtitles during analysis")}
              </label>
              <p className="muted">
                {tr(
                  "Search for missing original-language, English, Simplified Chinese, and Traditional Chinese subtitles. The agent aligns them against source subtitles, checks them, and prepares PGS tracks for your review.",
                )}
              </p>
              <label>
                {tr("Original language codes (optional)")}
                <input
                  value={originalLanguages}
                  onChange={(e) => setOriginalLanguages(e.target.value)}
                  placeholder={tr("e.g. ko or ja,en")}
                />
                <small>
                  {tr(
                    "Used for original-language track flags and subtitle searches. You can also confirm these codes in Track Selection.",
                  )}
                </small>
              </label>
            </fieldset>
            <label>
              {tr("Audio analysis maximum rounds")}
              <input
                type="number"
                required
                min="1"
                max="30"
                step="1"
                value={audioRounds}
                onChange={(e) => setAudioRounds(Number(e.target.value))}
              />
              <small>
                {tr(
                  "The agent stops earlier when differences are clear. At this limit, unresolved differences are summarized for your review.",
                )}
              </small>
            </label>
            <label>
              {tr("Screenshot selection strategy")}
              <select
                aria-label={tr("Screenshot selection strategy")}
                value={policy.strategy ?? "local"}
                onChange={(e) =>
                  setPolicy({
                    ...policy,
                    strategy: e.target.value as "local" | "agent",
                  })
                }
              >
                <option value="local">
                  {tr("Local filtering · 200 scene samples (default)")}
                </option>
                <option value="agent">
                  {tr("Agent review · sample more until enough good choices")}
                </option>
              </select>
              <small>
                {tr(
                  "Local mode checks image quality and duplicates without calling the agent. Best starts empty; add frames from Shortlist yourself.",
                )}
              </small>
            </label>
            {policy.strategy === "agent" && (
              <>
                <label>
                  {tr("Best screenshot candidates")}
                  <input
                    type="number"
                    required
                    min="2"
                    max="40"
                    step="1"
                    value={policy.best_count ?? 30}
                    onChange={(e) =>
                      setPolicy({
                        ...policy,
                        best_count: Number(e.target.value),
                      })
                    }
                  />
                  <small>
                    {tr(
                      "Review 30–40 choices, then pick your final pairs, such as 7 per codec. Agent mode defaults to 30 and samples additional windows when needed.",
                    )}
                  </small>
                </label>
                <label>
                  {tr(
                    "Representative frames (remaining frames show encoding challenges)",
                  )}
                  <input
                    type="number"
                    min="0"
                    max="7"
                    value={policy.representative}
                    onChange={(e) =>
                      setPolicy({
                        ...policy,
                        count: 7,
                        representative: +e.target.value,
                        encode_challenging: 7 - +e.target.value,
                      })
                    }
                  />
                </label>
              </>
            )}
            <label>
              {tr("Screenshot scan decoder")}
              <select
                value={policy.decoder ?? "cuda"}
                onChange={(e) =>
                  setPolicy({
                    ...policy,
                    decoder: e.target.value as "cpu" | "cuda",
                  })
                }
              >
                <option value="cpu">CPU</option>
                <option value="cuda">{tr("NVIDIA GPU (CPU fallback)")}</option>
              </select>
            </label>
            <p className="muted">
              {tr(
                "GPU accelerates the candidate scan when available. Final screenshots use CPU decoding to preserve picture-type labels.",
              )}
            </p>
            <label>
              {tr("Screenshot selection policy")}
              <textarea
                rows={5}
                value={policy.policy}
                onChange={(e) =>
                  setPolicy({ ...policy, policy: e.target.value })
                }
              />
            </label>
            <button
              disabled={
                !source ||
                !settings.data ||
                !config.profiles[profile] ||
                (paired && !config.profiles[secondProfile]) ||
                create.isPending ||
                lookup.isPending ||
                (imdbActive && !movie)
              }
            >
              {create.isPending
                ? tr("Creating…")
                : tr("Create job & analyze →")}
            </button>
            <ErrorBox error={create.error} />
          </form>
        </section>
      </div>
    </>
  );
}

function JobPage({ config }: { config: Config }) {
  const tabNav = useRef<HTMLElement>(null);
  const [params, setParams] = useSearchParams();
  const panel = params.get("panel");
  const setPanel = (value: string | null) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (value) next.set("panel", value);
        else next.delete("panel");
        return next;
      },
      { replace: true },
    );
  const { pathname } = useLocation();
  const { id } = useParams(),
    query = useQueryClient();
  const variants = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api<Job[]>("/jobs"),
    refetchInterval: 10000,
  });
  const navigate = useNavigate();
  const job = useQuery({
    queryKey: ["job", id],
    queryFn: () => api<Job>(`/jobs/${id}`),
    refetchInterval: 5000,
  });
  useEffect(() => {
    const stream = new EventSource(`/api/jobs/${id}/events`);
    let refreshTimer: number | undefined;
    const refresh = () => {
      if (refreshTimer !== undefined) return;
      refreshTimer = window.setTimeout(() => {
        refreshTimer = undefined;
        // Coalesce bursts and let in-flight reads finish instead of cancelling
        // and restarting them for every artifact/progress event.
        query.invalidateQueries(
          { queryKey: ["job", id] },
          { cancelRefetch: false },
        );
        query.invalidateQueries(
          { queryKey: ["screenshots", id] },
          { cancelRefetch: false },
        );
      }, 1000);
    };
    const refreshTitles = () => {
      refresh();
      query.invalidateQueries({ queryKey: ["job"] });
      query.invalidateQueries({ queryKey: ["jobs"] });
      query.invalidateQueries({ queryKey: ["queue"] });
    };
    stream.addEventListener("title_updated", refreshTitles);
    [
      "ready",
      "state_changed",
      "tracks_selected",
      "release_details_saved",
      "task_started",
      "task_pause_requested",
      "task_pause_available",
      "task_pause_unavailable",
      "task_paused",
      "task_resumed",
      "task_progress",
      "task_failed",
      "task_completed",
      "tracks_updated",
      "discovered_subtitle_removed",
      "uploaded_subtitle_removed",
      "artifact_created",
      "screenshot_best_updated",
      "screenshot_decoder_selected",
    ].forEach((name) => stream.addEventListener(name, refresh));
    return () => {
      stream.close();
      window.clearTimeout(refreshTimer);
    };
  }, [id, query]);
  useEffect(() => {
    const nav = tabNav.current;
    const active = nav?.querySelector<HTMLElement>('[aria-current="page"]');
    if (nav && active)
      nav.scrollLeft +=
        active.getBoundingClientRect().left -
        nav.getBoundingClientRect().left -
        12;
  }, [pathname, job.data?.id]);
  if (job.error && (!job.data || !isConnectionError(job.error)))
    return <ErrorBox error={job.error} />;
  if (!job.data) return <div className="loading">{tr("Loading job…")}</div>;
  const j = job.data;
  const siblings = groupLibrary(variants.data ?? []).find((group) =>
    group.some((item) => item.id === j.id),
  ) ?? [j];
  const inputTabs = new Set(
    failedTasks(j).map((task) => workspacePage(taskPage(task.type))),
  );
  const manualPage: Record<string, string> = {
    WAITING_FOR_TRACK_SELECTION: "tracks",
    WAITING_FOR_ENCODE_SELECTION: "video",
    WAITING_FOR_SCREENSHOT_SELECTION: "review",
    WAITING_FOR_RELEASE_DETAILS: "release",
  };
  if (manualPage[j.state]) inputTabs.add(manualPage[j.state]);
  const needsTracks =
    j.tracks_editable &&
    j.track_analysis_complete &&
    (!j.track_selection || j.subtitle_discovery?.review_required);
  if (needsTracks) inputTabs.add("tracks");
  return (
    <>
      <Link className="back" to="/">
        {tr("← All jobs")}
      </Link>
      {job.error && (
        <p className="error" role="status">
          {tr(
            "Connection interrupted. Showing the last update while reconnecting.",
          )}
        </p>
      )}
      <header className="movie-header">
        <FilmArtwork job={j} large />
        <div className="movie-heading">
          <div className="eyebrow">{tr("MOVIE WORKSPACE")}</div>
          <h1>{j.title}</h1>
          <p>{j.source_path}</p>
          {j.imdb_id && (
            <a
              href={`https://www.imdb.com/title/${j.imdb_id}/`}
              target="_blank"
              rel="noreferrer"
            >
              {tr("IMDb: ")}
              {j.imdb_id} ↗
            </a>
          )}
          <MovieTitlePicker key={j.id} job={j} />
        </div>
        <div className="movie-context-bar">
          <div className="movie-context-main">
            <div className="workspace-variant-picker">
              {siblings.length > 1 ? (
                <>
                  <label htmlFor="workspace-variant">
                    {tr("Encoding variant")}
                  </label>
                  <select
                    id="workspace-variant"
                    value={j.id}
                    onChange={(event) =>
                      navigate(
                        `/jobs/${event.target.value}/${workspacePage(pathname.split("/").filter(Boolean)[2] ?? "")}`,
                      )
                    }
                  >
                    {siblings.map((item, index) => (
                      <option key={item.id} value={item.id}>
                        {item.analysis_profile}
                        {siblings.filter(
                          (variant) =>
                            variant.analysis_profile === item.analysis_profile,
                        ).length > 1
                          ? ` (${index + 1})`
                          : ""}
                      </option>
                    ))}
                  </select>
                </>
              ) : (
                <>
                  <span className="workspace-context-label">
                    {tr("Encoding variant")}
                  </span>
                  <strong className="workspace-profile">
                    {j.analysis_profile}
                  </strong>
                </>
              )}
            </div>
            <div className="workspace-status">
              <span className="workspace-context-label">{tr("Status")}</span>
              <div className="job-status-badges">
                <JobStatus job={j} />
              </div>
              {needsTracks && !j.state.startsWith("WAITING") && (
                <Link
                  className="workspace-track-attention"
                  to={`/jobs/${j.id}/tracks`}
                >
                  {tr("Track selection needed")} →
                </Link>
              )}
            </div>
          </div>
          <div className="workspace-tools">
            <button className="secondary" onClick={() => setPanel("files")}>
              <Icon name="incoming" size={16} />
              {tr("Files")}
            </button>
            <button className="secondary" onClick={() => setPanel("activity")}>
              <Icon name="activity" size={16} />
              {tr("Activity")}
            </button>
          </div>
        </div>
      </header>
      {failedTasks(j).length > 0 && (
        <div className="workspace-alert" role="status">
          <span>
            {tr("{count} task(s) need attention", {
              count: failedTasks(j).length,
            })}
          </span>
          {failedTasks(j).map((task) => (
            <Link
              key={task.id}
              to={`/jobs/${j.id}/${workspacePage(taskPage(task.type))}`}
            >
              {tr(readable(task.type))} →
            </Link>
          ))}
          <button className="text-button" onClick={() => setPanel("activity")}>
            {tr("Open activity")}
          </button>
        </div>
      )}
      {j.analysis.smoke_test && (
        <div className="callout" role="status">
          <h2>{tr("Smoke test — source video reused")}</h2>
          <p>
            {tr(
              "Video encoding and encode validation are skipped. The remux uses the uncropped source video; comparison images reuse cropped source frames. Outputs are marked SMOKE-TEST.",
            )}
          </p>
        </div>
      )}
      <nav className="tabs" ref={tabNav} aria-label={tr("Job pages")}>
        {[
          ["", "Overview"],
          ["video", "Video"],
          ["tracks", "Tracks"],
          ["review", "Review"],
          ["release", "Release"],
        ].map(([path, label]) => (
          <NavLink
            key={path}
            end={path === ""}
            to={`/jobs/${id}/${path}`}
            className={({ isActive }) =>
              `${isActive ? "active" : ""} ${inputTabs.has(path) ? "needs-input" : ""}`
            }
            title={inputTabs.has(path) ? tr("Your input is needed") : undefined}
          >
            {tr(label)}
          </NavLink>
        ))}
      </nav>
      <Routes>
        <Route index element={<Overview job={j} stages={config.stages} />} />
        <Route path="tracks" element={<Tracks key={j.id} job={j} />} />
        <Route path="video" element={<VideoWorkspace key={j.id} job={j} />} />
        <Route path="review" element={<Gallery job={j} />} />
        <Route
          path="crf"
          element={
            <Navigate replace to={`/jobs/${id}/video?view=calibration`} />
          }
        />
        <Route
          path="encode"
          element={<Navigate replace to={`/jobs/${id}/video?view=status`} />}
        />
        <Route
          path="screenshots"
          element={<Navigate replace to={`/jobs/${id}/review`} />}
        />
        <Route
          path="release"
          element={
            <Release
              key={j.id}
              job={j}
              config={config}
              controls={(() => {
                const task = [...j.tasks]
                  .filter((t) => t.type === "generate_release")
                  .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
                return task ? <TaskCard task={task} /> : null;
              })()}
            />
          }
        />
        <Route
          path="artifacts"
          element={<Navigate replace to={`/jobs/${id}?panel=files`} />}
        />
      </Routes>
      {(panel === "files" || panel === "activity") && (
        <WorkspaceUtility
          title={panel === "files" ? tr("Files") : tr("Activity")}
          onClose={() => setPanel(null)}
        >
          {panel === "files" ? (
            <Artifacts job={j} />
          ) : (
            <>
              <p className="muted">
                {tr("Task history, diagnostics and live logs for this encode.")}
              </p>
              {[...j.tasks]
                .sort((a, b) => b.created_at.localeCompare(a.created_at))
                .map((task) => (
                  <details className="activity-attempt" key={task.id}>
                    <summary>
                      {tr(readable(task.type))} · {tr(readable(task.status))} ·{" "}
                      {tr("Attempt ")}
                      {task.attempt}
                    </summary>
                    <TaskCard task={task} />
                    <pre>{JSON.stringify(task.progress_detail, null, 2)}</pre>
                  </details>
                ))}
              <JobTaskLog key={j.id} job={j} />
              <AgentTranscript job={j} />
            </>
          )}
        </WorkspaceUtility>
      )}
    </>
  );
}

function Overview({ job, stages }: { job: Job; stages: string[] }) {
  const video = job.analysis.video;
  const active = job.tasks.filter((task) =>
    ["RUNNING", "QUEUED"].includes(task.status),
  );
  const videoTask = [...job.tasks]
    .filter((task) => ["encode", "validate", "mux"].includes(task.type))
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  const videoLabel =
    job.validation.valid === false
      ? tr("Validation needs attention")
      : job.state === "COMPLETE" || job.validation.valid
        ? tr("Video ready")
        : videoTask
          ? tr(readable(videoTask.type)) +
            " · " +
            tr(readable(videoTask.status))
          : tr("Target & calibration");
  const decisions = [
    ...((job.tracks_editable &&
      (!job.track_selection || job.subtitle_discovery?.review_required)) ||
    job.state === "WAITING_FOR_TRACK_SELECTION"
      ? [
          {
            page: "tracks",
            title: tr("Choose the tracks to preserve"),
            detail: job.track_analysis_complete
              ? tr("Review audio and subtitles, then confirm shared choices.")
              : tr("Track review is running alongside video processing."),
          },
        ]
      : []),
    ...(job.state === "WAITING_FOR_ENCODE_SELECTION"
      ? [
          {
            page: "video",
            title: tr("Your encode decision is ready"),
            detail: tr("Choose your target and start the encode."),
          },
        ]
      : []),
    ...(job.state === "WAITING_FOR_SCREENSHOT_SELECTION"
      ? [
          {
            page: "review",
            title: tr("Choose your final screenshots"),
            detail: tr(
              "Review the recommendations and choose 1–15 comparison pairs.",
            ),
          },
        ]
      : []),
    ...(job.state === "WAITING_FOR_RELEASE_DETAILS"
      ? [
          {
            page: "release",
            title: tr("Add your release details"),
            detail: tr("Confirm the shared details to generate this release."),
          },
        ]
      : []),
  ];
  return (
    <div className="workspace-overview">
      <section className="overview-editorial">
        <div className="eyebrow">{tr("AT A GLANCE")}</div>
        <h2>
          {job.state === "COMPLETE"
            ? tr("Your release is ready")
            : tr("A place for every decision.")}
        </h2>
        <p>
          {tr(
            "Video, tracks and release details can move forward independently. Pick up where your attention is needed.",
          )}
        </p>
        <div className="workspace-lanes">
          <Link to="video">
            <small>{tr("THIS ENCODE")}</small>
            <strong>{tr("Video")}</strong>
            <span className="lane-state">{videoLabel}</span>
            <span>{tr("Target, progress and quality")} →</span>
          </Link>
          <Link to="tracks">
            <small>{tr("SHARED BY SOURCE")}</small>
            <strong>{tr("Tracks")}</strong>
            <span className="lane-state">
              {job.track_selection
                ? tr("Confirmed")
                : job.track_analysis_complete
                  ? tr("Ready to select")
                  : tr("In progress")}
            </span>
            <span>{tr("Audio, subtitles and evidence")} →</span>
          </Link>
          <Link to="release">
            <small>{tr("SHARED DETAILS · ENCODE OUTPUT")}</small>
            <strong>{tr("Release")}</strong>
            <span className="lane-state">
              {job.analysis.release_result
                ? tr("Files ready")
                : job.analysis.release_details
                  ? tr("Draft saved")
                  : tr("Draft anytime")}
            </span>
            <span>{tr("Details, preview and downloads")} →</span>
          </Link>
        </div>
      </section>
      <div className="overview-columns">
        <section className="decision-list">
          <div className="section-heading">
            <h2>{tr("Your decisions")}</h2>
            <span className="badge">{decisions.length}</span>
          </div>
          {decisions.map((decision, index) => (
            <Link
              className="decision-row"
              key={decision.page}
              to={decision.page}
            >
              <span className="decision-index">
                {String(index + 1).padStart(2, "0")}
              </span>
              <div>
                <h3>{decision.title}</h3>
                <p>{decision.detail}</p>
              </div>
              <span aria-hidden="true">↗</span>
            </Link>
          ))}
          {!decisions.length && (
            <p className="muted">
              {tr(
                "No decisions waiting. You can review tracks or prepare release details anytime.",
              )}
            </p>
          )}
          {job.state === "COMPLETE" && (
            <Link className="button" to="release">
              {tr("Open release")} →
            </Link>
          )}
        </section>
        <section className="current-work">
          <div className="section-heading">
            <h2>{tr("Current work")}</h2>
            <span className="muted">
              {active.length} {tr("active")}
            </span>
          </div>
          {active.map((task) => (
            <div className="current-work-row" key={task.id}>
              <Link to={workspacePage(taskPage(task.type))}>
                <strong>{tr(readable(task.type))}</strong>
                <span>{tr(readable(task.status))}</span>
              </Link>
              <progress
                aria-label={tr("Task progress")}
                value={
                  taskProgress(task).indeterminate
                    ? undefined
                    : taskProgress(task).percent
                }
                max="100"
              />
            </div>
          ))}
          {!active.length && (
            <p className="muted">{tr("No tasks are running.")}</p>
          )}
          {failedTasks(job).map((task) => (
            <TaskCard task={task} key={task.id} />
          ))}
        </section>
      </div>
      <details className="workspace-disclosure">
        <summary>{tr("Source details & workflow history")}</summary>
        <section className="source-summary">
          <h3>{tr("Source details")}</h3>
          {video ? (
            <div className="metrics">
              <div>
                <small>{tr("VIDEO")}</small>
                <strong>
                  {video.codec.toUpperCase()} · {video.bit_depth}
                  {tr("-bit")}
                </strong>
              </div>
              <div>
                <small>{tr("RESOLUTION")}</small>
                <strong>
                  {video.width} × {video.height}
                </strong>
              </div>
              <div>
                <small>{tr("FRAME RATE")}</small>
                <strong>{video.fps}</strong>
              </div>
              <div>
                <small>{tr("DURATION")}</small>
                <strong>{clock(video.duration)}</strong>
              </div>
            </div>
          ) : (
            <p>{tr("Source analysis is queued or running.")}</p>
          )}
          <p className="artifact-path">{job.source_path}</p>
          <h3>{tr("HandBrake crop")}</h3>
          <div className="crop">
            {Object.entries(job.analysis.crop ?? {}).map(([key, value]) => (
              <div key={key}>
                <small>{tr(key)}</small>
                <strong>
                  {value}
                  {tr("px")}
                </strong>
              </div>
            ))}
          </div>
          <h3>{tr("Workflow")}</h3>
          <div className="workflow-history">
            {stages
              .filter(
                (stage) =>
                  stage !== "NEW" &&
                  (job.analysis.workflow !== "uhd" ||
                    stage !== "RUNNING_CRF_ANALYSIS"),
              )
              .map((stage) => (
                <span
                  key={stage}
                  className={stage === job.state ? "current" : ""}
                >
                  {tr(readable(stage))}
                </span>
              ))}
          </div>
        </section>
      </details>
    </div>
  );
}

function VideoWorkspace({ job }: { job: Job }) {
  const [params] = useSearchParams();
  const [view, setView] = useState(
    params.get("view") ?? (videoHasStarted(job) ? "status" : "calibration"),
  );
  // Keep the chosen view stable as background updates arrive.
  const started = videoHasStarted(job);
  return (
    <div className="video-workspace">
      <div className="workspace-section-heading">
        <div>
          <div className="eyebrow">{tr("THIS ENCODE")}</div>
          <h2>{tr("Video")}</h2>
          <p>
            {tr(
              "From target selection to the finished encode, in one workspace.",
            )}
          </p>
        </div>
        <div
          className="segmented-control"
          role="group"
          aria-label={tr("Video view")}
        >
          <button
            className={view === "calibration" ? "" : "secondary"}
            aria-pressed={view === "calibration"}
            onClick={() => setView("calibration")}
          >
            {tr("Calibration & target")}
          </button>
          <button
            className={view === "status" ? "" : "secondary"}
            aria-pressed={view === "status"}
            onClick={() => setView("status")}
          >
            {tr("Progress & quality")}
          </button>
        </div>
      </div>
      {started && view === "calibration" && (
        <p className="scope-note">
          {tr(
            "Your encode has started. Saved calibration remains available here.",
          )}
        </p>
      )}
      <div hidden={view !== "calibration"}>
        <CRF job={job} />
      </div>
      <div hidden={view !== "status"}>
        <EncodeStatus job={job} />
      </div>
    </div>
  );
}

function CRF({ job }: { job: Job }) {
  return job.analysis.workflow === "uhd" ? (
    <UHDEncoding key={job.id} job={job} />
  ) : (
    <SDRCRF key={job.id} job={job} />
  );
}

function SDRCRF({ job }: { job: Job }) {
  const saved = job.encode_config?.data;
  const [draftMode, setMode] = useState<RateControl | null>(null);
  const mode = saved
    ? (saved.rate_control ?? "crf")
    : (draftMode ?? job.analysis.default_rate_control ?? "crf");
  const [draftCRF, setCRF] = useState("");
  const crf = saved ? String(saved.crf ?? "") : draftCRF;
  const bitrate = useBitrateInput(saved?.bitrate_kbps, Boolean(saved));
  const query = useQueryClient();
  const confirm = useMutation({
    mutationFn: () =>
      api(`/jobs/${job.id}/encode-selection`, {
        codec: job.analysis_profile.startsWith("x264") ? "x264" : "x265",
        profile: job.analysis_profile,
        rate_control: mode,
        ...(mode === "crf"
          ? { crf: Number(crf) }
          : { bitrate_kbps: bitrate.kbps }),
      }),
    onSuccess: () => query.invalidateQueries({ queryKey: ["job", job.id] }),
  });
  const smoke = useMutation({
    mutationFn: () => api<Job>(`/jobs/${job.id}/smoke-test`, {}),
    onSuccess: (result) => {
      query.setQueryData(["job", job.id], result);
      query.invalidateQueries({ queryKey: ["jobs"] });
      query.invalidateQueries({ queryKey: ["queue"] });
    },
  });
  const task = latestTask({
    ...job,
    tasks: job.tasks.filter((t) => t.type === "crf_analysis"),
  });
  if (!job.crf && task)
    return (
      <>
        <div className="section-heading">
          <div>
            <h2>{tr("Calibrating your encoding target")}</h2>
            <p>
              {tr("CRF Studio measures CRF 13 and 20 using ")}
              {job.analysis_profile}
              {tr(
                ". The bitrate / QP curve will appear when analysis completes.",
              )}
            </p>
          </div>
        </div>
        <TaskCard task={task} />
      </>
    );
  if (!job.crf)
    return (
      <Empty title={tr("CRF analysis is not queued yet")}>
        {tr(
          "CRF analysis starts after the source scan. Track review runs alongside it.",
        )}
      </Empty>
    );
  const { samples, profile_snapshot } = job.crf.data;
  const crfMin = profile_snapshot?.crf_min ?? 0;
  const crfMax = profile_snapshot?.crf_max ?? 51;
  return (
    <>
      {task && <TaskCard task={task} />}
      <div className="section-heading">
        <div>
          <h2>{tr("Find your encoding target")}</h2>
          <p>
            {tr("Measured samples and predicted values for ")}
            {job.analysis_profile}
            {tr(
              ". Pin a bitrate to inspect its predicted QP and approximate CRF.",
            )}
          </p>
        </div>
        <Badge>
          {job.encode_config ? tr("TARGET SAVED") : tr("CHOOSE A TARGET")}
        </Badge>
      </div>
      <BitrateCurve
        key={job.id}
        jobId={job.id}
        samples={samples}
        canChoose={job.state === "WAITING_FOR_ENCODE_SELECTION"}
        crfMin={crfMin}
        crfMax={crfMax}
        choose={(n) => {
          setMode("crf");
          setCRF(String(n));
        }}
        chooseBitrate={(kbps) => {
          setMode("bitrate");
          bitrate.choose(kbps);
        }}
      />
      <section
        className={
          job.state === "WAITING_FOR_ENCODE_SELECTION" ? "needs-input" : ""
        }
      >
        <h2>{tr("Final encode selection")}</h2>
        <form
          className="inline-form"
          onSubmit={(e) => {
            e.preventDefault();
            if (mode !== "bitrate" || bitrate.kbps !== null) confirm.mutate();
          }}
        >
          <label>
            {tr("Profile")}
            <input value={job.analysis_profile} readOnly />
          </label>
          <label>
            {tr("Rate control")}
            <select
              aria-label={tr("Rate control")}
              value={mode}
              disabled={
                job.state !== "WAITING_FOR_ENCODE_SELECTION" ||
                confirm.isPending ||
                smoke.isPending
              }
              onChange={(e) => {
                setMode(e.target.value as RateControl);
                confirm.reset();
              }}
            >
              <option value="crf">{tr("Constant quality (CRF)")}</option>
              <option value="bitrate">{tr("Average bitrate (2-pass)")}</option>
            </select>
          </label>
          {mode === "crf" ? (
            <label>
              CRF
              <input
                required
                type="number"
                min={crfMin}
                max={crfMax}
                step="0.1"
                value={crf}
                disabled={job.state !== "WAITING_FOR_ENCODE_SELECTION"}
                onChange={(e) => setCRF(e.target.value)}
              />
            </label>
          ) : (
            <label>
              {tr("Target video bitrate ({unit})", { unit: bitrate.unit })}
              <input
                required
                type="number"
                {...bitrate.input}
                disabled={job.state !== "WAITING_FOR_ENCODE_SELECTION"}
                onChange={(e) => bitrate.edit(e.target.value)}
              />
            </label>
          )}
          <button
            disabled={
              (mode === "crf" ? crf === "" : bitrate.kbps === null) ||
              confirm.isPending ||
              smoke.isPending ||
              job.state !== "WAITING_FOR_ENCODE_SELECTION"
            }
          >
            {tr("Confirm & add to queue →")}
          </button>
        </form>
        <p className="muted">
          {mode === "bitrate"
            ? tr(
                "Two full passes target the average video bitrate. Audio and container overhead add to the final file size.",
              )
            : tr(
                "Constant quality adjusts the bitrate to maintain your chosen CRF.",
              )}
        </p>
        <ErrorBox error={confirm.error} />
        <p className="muted">
          {editableEncodingTask(job) && (
            <>
              <Link to={`/jobs/${job.id}/encode`}>
                {tr("Change the saved encoding target →")}
              </Link>{" "}
            </>
          )}
          {tr(
            "Queued jobs start when a slot is available and continue when you close your browser. ",
          )}
          <Link to="/queue">{tr("Manage queue →")}</Link>
        </p>
      </section>
      {job.state === "WAITING_FOR_ENCODE_SELECTION" && (
        <section>
          <h2>{tr("Test the remaining steps")}</h2>
          <p>
            {tr(
              "Reuse the source video to test remuxing, screenshot selection, and rendering. Encoding and encode validation are skipped. This job and its outputs will be marked SMOKE-TEST; use a separate job for a real encode.",
            )}
          </p>
          <button
            type="button"
            className="secondary"
            disabled={confirm.isPending || smoke.isPending}
            onClick={() => smoke.mutate()}
          >
            {smoke.isPending
              ? tr("Queueing smoke test…")
              : tr("Run smoke test — skip encoding")}
          </button>
          <ErrorBox error={smoke.error} />
        </section>
      )}
      <details className="workspace-disclosure">
        <summary>{tr("Measured samples")}</summary>
        <section>
          <h2>{tr("Measured samples")}</h2>
          <table>
            <thead>
              <tr>
                <th>CRF</th>
                <th>{tr("Bitrate")}</th>
                <th>{tr("Average B-frame QP")}</th>
              </tr>
            </thead>
            <tbody>
              {samples.map((p) => (
                <tr key={p.crf}>
                  <td>{p.crf}</td>
                  <td>{(p.bitrate_kbps / 1000).toFixed(3)} Mbps</td>
                  <td>{p.average_qp?.toFixed(2) ?? "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </details>
    </>
  );
}

function TaskCard({ task }: { task: Task }) {
  return <TaskAttempt key={task.id} task={task} />;
}

function TaskAttempt({ task }: { task: Task }) {
  const pause = encodingPauseState(task);
  const query = useQueryClient();
  const progress = taskProgress(task);
  const action = useMutation({
    mutationFn: (verb: string) => api(`/tasks/${task.id}/${verb}`, {}),
    // Refresh even after a stale retry request, and reset mutation errors when
    // a newer attempt replaces this keyed component.
    onSettled: () => query.invalidateQueries({ queryKey: ["job"] }),
  });
  return (
    <section className="task-card">
      <div className="section-heading">
        <h2>
          {task.type === "crf_analysis"
            ? tr("CRF analysis progress")
            : tr(readable(task.type))}
        </h2>
        <Badge>{pause?.status ?? task.status}</Badge>
      </div>
      {pause && (task.pause_requested || task.paused_at) && (
        <p
          role="status"
          className={`callout ${pause.status === "Paused" ? "needs-input" : ""}`}
        >
          {tr(pause.status)}
          {tr(
            ". Your progress is retained. Paused encodes release their encoding slot after confirmation; resuming waits for capacity.",
          )}
        </p>
      )}
      {task.type === "crf_analysis" ? (
        <CRFProgress task={task} />
      ) : (
        <>
          {typeof task.progress_detail.phase === "string" && (
            <p role="status">{task.progress_detail.phase}</p>
          )}
          <progress
            aria-label={tr("Task progress")}
            value={progress.indeterminate ? undefined : progress.percent}
            max="100"
          />
          <div className="section-heading">
            <span>{tr(progress.label)}</span>
            <small>
              {tr("Attempt ")}
              {task.attempt}
            </small>
          </div>
          {typeof task.progress_detail.tool_percentage === "number" && (
            <p className="muted">
              {String(task.progress_detail.tool)} ·{" "}
              {task.progress_detail.tool_percentage.toFixed(1)}%
            </p>
          )}
          {typeof task.progress_detail.pass_number === "number" && (
            <p className="muted">
              {tr("Pass ")}
              {task.progress_detail.pass_number} {tr("of")}{" "}
              {task.progress_detail.pass_count}
              {typeof task.progress_detail.pass_percentage === "number" &&
                tr(" · {value1}% of this pass", {
                  value1: task.progress_detail.pass_percentage.toFixed(1),
                })}
            </p>
          )}
          <div className="metrics">
            {Object.entries(task.progress_detail)
              .filter(([key]) => progressMetrics.has(key))
              .map(([k, v]) => (
                <div key={k}>
                  <small>{tr(readable(k))}</small>
                  <strong>
                    {typeof v === "number"
                      ? k.includes("seconds")
                        ? clock(v)
                        : k.endsWith("bytes")
                          ? tr("{value1} MiB", {
                              value1: (v / 1024 / 1024).toFixed(1),
                            })
                          : Number.isInteger(v)
                            ? v.toLocaleString(locale())
                            : v.toFixed(1)
                      : String(v ?? "—")}
                  </strong>
                </div>
              ))}
          </div>
        </>
      )}
      {task.error_message && <div className="error">{task.error_message}</div>}
      {["FAILED", "CANCELLED"].includes(task.status) && (
        <button
          className="needs-input"
          disabled={action.isPending}
          onClick={() => action.mutate("retry")}
        >
          {tr("Retry this stage")}
        </button>
      )}
      <EncodingPauseButton task={task} />
      {["RUNNING", "QUEUED"].includes(task.status) && (
        <button
          className="secondary"
          disabled={action.isPending || task.cancel_requested}
          onClick={() => action.mutate("cancel")}
        >
          {task.cancel_requested ? tr("Cancelling…") : tr("Cancel task")}
        </button>
      )}
      <ErrorBox error={action.error} />
    </section>
  );
}

function EncodeStatus({ job }: { job: Job }) {
  const task = latestTask({
    ...job,
    tasks: job.tasks.filter((item) =>
      ["encode", "validate", "prepare_tracks", "mux"].includes(item.type),
    ),
  });
  return (
    <>
      <EncodeTargetEditor key={job.id} job={job} />
      {task ? (
        <TaskCard task={task} />
      ) : (
        <Empty title={tr("No running encode")}>
          {tr(
            "Choose an encoding target in CRF analysis. You can select tracks while the video encodes.",
          )}
        </Empty>
      )}
      <div className="video-results">
        <EncoderSummary job={job} />
        <VideoQuality job={job} />
      </div>
      <details className="workspace-disclosure">
        <summary>{tr("Saved configuration & recorded commands")}</summary>
        <EncodingConfiguration job={job} />
      </details>
      {job.validation.valid !== undefined && (
        <section>
          <h2>
            {tr("Encode validation")}{" "}
            <Badge>
              {job.validation.skipped
                ? tr("SKIPPED")
                : job.validation.valid
                  ? tr("PASSED")
                  : tr("FAILED")}
            </Badge>
          </h2>
          {job.validation.errors?.map((e) => (
            <p className="error" key={e}>
              {e}
            </p>
          ))}
          {job.validation.warnings?.map((e) => (
            <p key={e}>{e}</p>
          ))}
          <details>
            <summary>{tr("Validation measurements")}</summary>
            <pre>{JSON.stringify(job.validation.metrics, null, 2)}</pre>
          </details>
        </section>
      )}
    </>
  );
}

function ScreenshotDecoderSettings({ job }: { job: Job }) {
  const current = job.screenshot_policy.decoder ?? "cuda";
  const [decoder, setDecoder] = useState(current);
  const query = useQueryClient();
  useEffect(() => setDecoder(current), [current, job.id]);
  const running = job.tasks.some(
    (task) => task.type === "generate_candidates" && task.status === "RUNNING",
  );
  const save = useMutation({
    mutationFn: () =>
      api<Job>(`/jobs/${job.id}/screenshots/decoder`, { decoder }, "PATCH"),
    onSuccess: (updated) => {
      query.setQueryData(["job", job.id], updated);
      query.invalidateQueries({ queryKey: ["job", job.id] });
    },
  });
  return (
    <section>
      <h2>{tr("Screenshot decoding")}</h2>
      <label>
        {tr("Screenshot scan decoder")}
        <select
          value={decoder}
          disabled={running || save.isPending}
          onChange={(e) => {
            setDecoder(e.target.value as "cpu" | "cuda");
            save.reset();
          }}
        >
          <option value="cpu">CPU</option>
          <option value="cuda">{tr("NVIDIA GPU (CPU fallback)")}</option>
        </select>
      </label>
      <p className="muted">
        {tr(
          "Applies to the next candidate scan or retry. GPU initialization failures fall back to CPU and are recorded in the task log. Final screenshots use CPU decoding to preserve picture-type labels.",
        )}
      </p>
      {running && (
        <p className="muted">
          {tr(
            "The current scan is running. To change its decoder, cancel the task, save your choice, then retry the stage.",
          )}
        </p>
      )}
      <button
        disabled={running || save.isPending || decoder === current}
        onClick={() => save.mutate()}
      >
        {save.isPending ? tr("Saving…") : tr("Save decoder")}
      </button>
      <ErrorBox error={save.error} />
    </section>
  );
}

function Gallery({ job }: { job: Job }) {
  const task = [...job.tasks]
    .filter((task) =>
      [
        "index_screenshot_frames",
        "capture_screenshot",
        "sync_screenshots",
        "generate_candidates",
        "select_screenshots",
        "render_screenshots",
      ].includes(task.type),
    )
    .sort((a, b) => b.created_at.localeCompare(a.created_at))[0];
  return (
    <ScreenshotGallery
      key={job.id}
      job={job}
      controls={
        <>
          {task && task.status !== "SUCCEEDED" && <TaskCard task={task} />}
          <details className="screenshot-settings">
            <summary>{tr("Screenshot settings and agent transcript")}</summary>
            <ScreenshotDecoderSettings key={job.id} job={job} />
            <AgentTranscript key={`agent-${job.id}`} job={job} />
          </details>
        </>
      }
    />
  );
}

function JobTaskLog({ job }: { job: Job }) {
  const [expanded, setExpanded] = useState(false);
  const [selected, setSelected] = useState("");
  const selectedTask = job.tasks.find((task) => task.id === selected);
  const { pathname } = useLocation();
  const task =
    selectedTask ??
    automaticLogTask(job, pathname.split("/").filter(Boolean)[2] ?? "");
  return (
    <section className="task-log" aria-labelledby="task-log-heading">
      <details
        className="log-fold"
        open={expanded}
        onToggle={(event) => setExpanded(event.currentTarget.open)}
      >
        <summary id="task-log-heading">
          {tr("Task log ")}
          {task && <Badge>{task.status}</Badge>}
        </summary>
        {expanded && (
          <>
            <label>
              {tr("View task log")}
              <select
                aria-label={tr("View task log")}
                value={selectedTask?.id ?? ""}
                disabled={job.tasks.length === 0}
                onChange={(e) => setSelected(e.target.value)}
              >
                <option value="">{tr("This page’s task (automatic)")}</option>
                {[...job.tasks]
                  .sort((a, b) => b.created_at.localeCompare(a.created_at))
                  .map((t) => (
                    <option key={t.id} value={t.id}>
                      {tr(readable(t.type))} {tr("· attempt ")}
                      {t.attempt} · {tr(readable(t.status))}
                    </option>
                  ))}
              </select>
            </label>
            {task ? (
              <>
                <small>
                  {tr(readable(task.type))} {tr("· attempt ")}
                  {task.attempt}
                  {task.status === "RUNNING" &&
                    tr(" · Live · refreshes every 3 seconds")}
                </small>
                <LogViewer task={task} />
              </>
            ) : (
              <p className="muted">
                {tr("No tasks yet. Logs will appear when processing begins.")}
              </p>
            )}
          </>
        )}
      </details>
    </section>
  );
}

function LogViewer({ task }: { task: Task }) {
  const logs = useQuery({
    // Fetch the final tail when a task finishes, even after live polling stops.
    queryKey: ["log", task.id, task.status],
    queryFn: () => api<{ text: string }>(`/tasks/${task.id}/logs?tail=true`),
    refetchInterval: task.status === "RUNNING" ? 3000 : false,
  });
  return (
    <>
      <ErrorBox error={logs.error} />
      <pre className="logs" aria-label={tr("Task log output")}>
        {logs.isPending
          ? tr("Loading task log…")
          : logs.data?.text || tr("No log output yet.")}
      </pre>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </QueryClientProvider>,
);
