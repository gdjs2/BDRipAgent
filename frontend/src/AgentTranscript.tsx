import { t as tr, locale } from "./i18n";
import { useEffect, useState } from "react";
import { applyAgentEvent, type AgentInvocation } from "./agent-transcript";
import type { Job } from "./types";

export function AgentTranscript({
  job,
  subtitles = false,
  naming = false,
}: {
  job: Job;
  subtitles?: boolean;
  naming?: boolean;
}) {
  const tasks = job.tasks
    .filter((task) =>
      naming
        ? task.type === "name_release"
        : subtitles
          ? [
              "analyze",
              "review_tracks",
              "discover_subtitles",
              "review_uploaded_subtitle",
              "review_uploaded_audio",
              "prepare_tracks",
              "mux",
            ].includes(task.type)
          : task.type === "select_screenshots",
    )
    .sort((a, b) => b.created_at.localeCompare(a.created_at));
  const [expanded, setExpanded] = useState(false);
  const [selected, setSelected] = useState("");
  const task = tasks.find((item) => item.id === selected) ?? tasks[0];
  const [runs, setRuns] = useState<AgentInvocation[]>([]);
  const [connection, setConnection] = useState("");
  useEffect(() => {
    setRuns([]);
    setConnection("");
    if (!task || !expanded) return;
    const stream = new EventSource(`/api/tasks/${task.id}/agent-events`);
    let cursor = 0;
    stream.onopen = () => setConnection("");
    stream.onerror = () =>
      setConnection("Reconnecting to the agent transcript…");
    stream.addEventListener("agent_output", (raw) => {
      const event = raw as MessageEvent;
      const id = Number(event.lastEventId);
      if (id <= cursor) return;
      cursor = id;
      const data = JSON.parse(event.data);
      if (data.type === "status" && data.agent_queue_state)
        setConnection(data.agent_queue_state === "waiting" ? data.text : "");
      if (data.type === "error" && !data.invocation_id)
        setConnection(data.text);
      setRuns((current) => applyAgentEvent(current, data));
    });
    stream.addEventListener("terminal", () => stream.close());
    return () => stream.close();
  }, [task?.id, expanded]);
  if (!task) return null;
  return (
    <section className="agent-transcript">
      <details
        className="log-fold"
        open={expanded}
        onToggle={(event) => setExpanded(event.currentTarget.open)}
      >
        <summary>
          {naming
            ? tr("Chinese naming agent")
            : subtitles
              ? tr("Track review agent")
              : tr("Screenshot agent")}
        </summary>
        {expanded && (
          <>
            <label>
              {subtitles || naming
                ? tr("Processing attempt")
                : tr("Selection attempt")}
              <select
                value={task.id}
                onChange={(event) => setSelected(event.target.value)}
              >
                {tasks.map((item) => (
                  <option key={item.id} value={item.id}>
                    {subtitles
                      ? `${tr(["analyze", "review_tracks"].includes(item.type) ? "Analysis" : item.type === "discover_subtitles" ? "Subtitle discovery" : item.type === "review_uploaded_subtitle" ? "Uploaded subtitle review" : item.type === "review_uploaded_audio" ? "Uploaded audio review" : item.type === "mux" ? "Mux" : "Preparation")} · `
                      : ""}
                    {tr("Attempt ")}
                    {item.attempt} ·{" "}
                    {new Date(item.created_at).toLocaleString(locale())} ·{" "}
                    {tr(item.status.toLowerCase())}
                  </option>
                ))}
              </select>
            </label>
            {connection && <p role="status">{tr(connection)}</p>}
            {!runs.length && (
              <p className="muted">
                {["RUNNING", "QUEUED"].includes(task.status)
                  ? tr("Waiting for the agent prompt…")
                  : subtitles
                    ? tr(
                        "No agent review was recorded. Clear content decisions use program checks.",
                      )
                    : tr("No transcript was recorded for this attempt.")}
              </p>
            )}
            {runs.map((run, index) => (
              <article key={run.id}>
                <h3>
                  {subtitles || naming
                    ? run.stage
                    : run.stage === "review"
                      ? tr("Review")
                      : tr("Shortlist")}{" "}
                  {tr("· Request ")}
                  {index + 1}
                </h3>
                <p className="muted" role="status">
                  {tr(run.status)}
                </p>
                <details>
                  <summary>
                    {tr("Prompt · ")}
                    {run.images.length} {tr("attached images")}
                  </summary>
                  <pre>{run.prompt}</pre>
                  <p className="muted">{run.images.join(", ")}</p>
                </details>
                <details
                  open={index === runs.length - 1 && task.status === "RUNNING"}
                  className="agent-response"
                >
                  <summary>{tr("Agent response")}</summary>
                  {run.messages.length ? (
                    run.messages.map((message) => (
                      <pre key={message.id}>{message.text}</pre>
                    ))
                  ) : (
                    <p className="muted">{tr("Waiting for response…")}</p>
                  )}
                </details>
              </article>
            ))}
          </>
        )}
      </details>
    </section>
  );
}
