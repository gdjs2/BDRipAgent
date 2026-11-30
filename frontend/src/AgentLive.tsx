import { t as tr, locale } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "./api";
import {
  applyLiveEvent,
  type Conversation,
  type History,
  type LiveEvent,
} from "./agent-live";

function responseText(text: string) {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}

export function AgentLive() {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [runs, setRuns] = useState<Conversation[]>([]);
  const [connection, setConnection] = useState("Connecting");
  const [error, setError] = useState("");
  const [before, setBefore] = useState<number | null>(null);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [following, setFollowing] = useState(true);
  const [retry, setRetry] = useState(0);
  const viewport = useRef<HTMLDivElement>(null);
  const follow = useRef(true);
  const version = useRef(0);
  useEffect(() => {
    let disposed = false;
    let stream: EventSource | undefined;
    const generation = ++version.current;
    setError("");
    setConnection("Connecting");
    api<History>("/agent/history")
      .then((history) => {
        if (disposed) return;
        setRuns(history.events.reduce(applyLiveEvent, []));
        setBefore(history.before_id);
        setMore(history.has_more);
        let cursor = history.cursor;
        stream = new EventSource(`/api/agent/events?after=${cursor}`);
        stream.onopen = () => setConnection("Live");
        stream.onerror = () => setConnection("Reconnecting");
        stream.addEventListener("agent_activity", (raw) => {
          if (disposed || generation !== version.current) return;
          const event = JSON.parse((raw as MessageEvent).data) as LiveEvent;
          if (event.event_id <= cursor) return;
          cursor = event.event_id;
          setRuns((current) => applyLiveEvent(current, event));
        });
      })
      .catch((reason) => {
        if (!disposed) {
          setError(reason.message);
          setConnection("Disconnected");
        }
      });
    return () => {
      disposed = true;
      stream?.close();
    };
  }, [retry]);
  useEffect(() => {
    if (follow.current && viewport.current)
      viewport.current.scrollTop = viewport.current.scrollHeight;
  }, [runs]);

  async function older() {
    if (!before || loading) return;
    setLoading(true);
    setError("");
    follow.current = false;
    setFollowing(false);
    const generation = version.current;
    const height = viewport.current?.scrollHeight ?? 0;
    const top = viewport.current?.scrollTop ?? 0;
    try {
      const history = await api<History>(`/agent/history?before_id=${before}`);
      if (version.current !== generation) return;
      setRuns((current) => {
        const existing = new Set(current.map((run) => run.id));
        return [
          ...history.events
            .reduce(applyLiveEvent, [])
            .filter((run) => !existing.has(run.id)),
          ...current,
        ];
      });
      setBefore(history.before_id);
      setMore(history.has_more);
      requestAnimationFrame(() => {
        if (viewport.current)
          viewport.current.scrollTop =
            top + viewport.current.scrollHeight - height;
      });
    } catch (reason) {
      setError((reason as Error).message);
    } finally {
      setLoading(false);
    }
  }
  const active = [...runs].reverse().find((run) => run.state === "running");
  const selectedRun =
    runs.find((run) => run.id === selectedId) ?? runs[runs.length - 1];
  return (
    <div className="agent-live-page">
      <header>
        <div>
          <div className="eyebrow">{tr("SHARED AGENT WORKSPACE")}</div>
          <h1>{tr("Agent Live")}</h1>
          <p>
            {tr("Every prompt. Every response. One live conversation feed.")}
          </p>
          <Link to="/agent/prompts" className="text-button">
            {tr("Edit agent prompts →")}
          </Link>
        </div>
        <span
          className={`agent-live-connection ${connection === "Live" ? "connected" : ""}`}
        >
          <i />
          {tr(connection)}
        </span>
      </header>
      <section className="agent-live-window">
        <div className="agent-live-toolbar">
          <div className="agent-live-current">
            <span className="agent-live-avatar">✦</span>
            <div>
              <strong>{active?.stage ?? tr("Agent conversations")}</strong>
              <small>
                {active
                  ? `${active.title} · ${active.profile}`
                  : tr("Recent activity · waiting for the next response")}
              </small>
            </div>
          </div>
          <button
            className={following ? "secondary" : ""}
            aria-pressed={following}
            onClick={() => {
              setSelectedId(null);
              follow.current = true;
              setFollowing(true);
              if (viewport.current)
                viewport.current.scrollTop = viewport.current.scrollHeight;
            }}
          >
            {following ? tr("Following live") : tr("↓ Follow live")}
          </button>
        </div>
        {error && (
          <div className="error" role="alert">
            {tr(error)}{" "}
            <button
              className="secondary"
              onClick={() => setRetry((value) => value + 1)}
            >
              {tr("Reconnect")}
            </button>
          </div>
        )}
        <div className="agent-conversation-workspace">
          <aside
            className="agent-conversation-list"
            aria-label={tr("Conversations")}
          >
            <div className="eyebrow">{tr("CONVERSATIONS")}</div>
            {[...runs].reverse().map((run) => (
              <button
                key={run.id}
                className={`secondary ${selectedRun?.id === run.id ? "selected" : ""}`}
                aria-pressed={selectedRun?.id === run.id}
                onClick={() => {
                  setSelectedId(run.id);
                  follow.current = false;
                  setFollowing(false);
                  if (viewport.current) viewport.current.scrollTop = 0;
                }}
              >
                <small>
                  {run.stage} ·{" "}
                  {tr(
                    run.state === "running"
                      ? "Responding"
                      : run.state === "error"
                        ? "Needs attention"
                        : "Complete",
                  )}
                </small>
                <strong>{run.title}</strong>
                <span>
                  {run.profile} ·{" "}
                  {new Date(run.created_at).toLocaleString(locale())}
                </span>
              </button>
            ))}
            {more && (
              <button className="secondary" disabled={loading} onClick={older}>
                {loading
                  ? tr("Loading conversations…")
                  : tr("Load earlier conversations")}
              </button>
            )}
          </aside>
          <div
            className="agent-live-feed"
            ref={viewport}
            tabIndex={0}
            aria-label={tr("Agent conversation history")}
            onScroll={() => {
              const el = viewport.current;
              if (!el) return;
              const bottom =
                el.scrollHeight - el.scrollTop - el.clientHeight < 70;
              follow.current = bottom;
              setFollowing(bottom);
            }}
          >
            {!runs.length && (
              <div className="agent-live-empty">
                <span>✦</span>
                <h2>
                  {connection === "Connecting"
                    ? tr("Opening the conversation…")
                    : tr("Ready when the agent is")}
                </h2>
                <p>
                  {tr(
                    "Subtitle reviews, screenshot selection and track analysis will appear here automatically.",
                  )}
                </p>
              </div>
            )}
            {runs
              .filter((run) => run.id === selectedRun?.id)
              .map((run) => (
                <article className="agent-live-conversation" key={run.id}>
                  <div className="agent-live-divider">
                    <span>{run.stage}</span>
                    <time dateTime={run.created_at}>
                      {new Date(run.created_at).toLocaleString(locale())}
                    </time>
                  </div>
                  <div className="agent-live-context">
                    <Link to={`/jobs/${run.job_id}`}>{run.title}</Link>
                    <span>{run.profile}</span>
                    <span className={`agent-live-state ${run.state}`}>
                      {run.state === "running"
                        ? tr("Responding")
                        : run.state === "error"
                          ? tr("Needs attention")
                          : tr("Complete")}
                    </span>
                  </div>
                  <div className="agent-live-prompt">
                    <div className="agent-live-role">
                      {tr("PROMPT ")}
                      <span>{tr("Application → agent")}</span>
                      {run.prompt_key && (
                        <Link
                          to={`/agent/prompts?task=${encodeURIComponent(run.prompt_key)}`}
                        >
                          {tr("Edit instructions · revision ")}
                          {run.prompt_revision ?? 0}
                        </Link>
                      )}
                    </div>
                    <pre>
                      {run.prompt.length > 420
                        ? run.prompt.slice(0, 420) + "…"
                        : run.prompt || tr("Loading prompt…")}
                    </pre>
                    {run.prompt.length > 420 && (
                      <details>
                        <summary>
                          {tr("Read full prompt · ")}
                          {run.prompt.length.toLocaleString(locale())}{" "}
                          {tr("characters")}
                        </summary>
                        <pre>{run.prompt}</pre>
                      </details>
                    )}
                    {!!run.images.length && (
                      <small>
                        {run.images.length} {tr("image attachments ·")}{" "}
                        {run.images.join(", ")}
                      </small>
                    )}
                  </div>
                  <div className="agent-live-response">
                    <div className="agent-live-role">
                      {tr("✦ AGENT")}{" "}
                      <span>
                        {run.state === "running"
                          ? tr("Streaming response")
                          : tr("Response")}
                      </span>
                    </div>
                    {run.messages.map((message) => (
                      <pre key={message.id}>{responseText(message.text)}</pre>
                    ))}
                    {!run.messages.length && (
                      <p className="muted">
                        {run.state === "running"
                          ? tr("The agent is reviewing the prompt…")
                          : tr("No response text was recorded.")}
                      </p>
                    )}
                    <div
                      className={`agent-live-status ${run.state}`}
                      role="status"
                    >
                      {run.state === "running" && <i />}
                      {tr(run.status)}
                    </div>
                  </div>
                </article>
              ))}
          </div>
        </div>
        <div className="agent-live-footer">
          <span>{tr("Prompts and responses are saved automatically.")}</span>
          <span>
            {runs.length} {tr("conversations loaded")}
          </span>
        </div>
      </section>
    </div>
  );
}
