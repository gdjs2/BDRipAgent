import { t as tr, locale } from "./i18n";
import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { api } from "./api";

type Prompt = {
  key: string;
  title: string;
  description: string;
  text: string;
  default_text: string;
  revision: number;
  customized: boolean;
  updated_at: string | null;
};
type Draft = { text: string; revision: number };
const storageKey = "bdrip-agent-prompt-drafts";
function readDrafts(): Record<string, Draft> {
  try {
    return JSON.parse(sessionStorage.getItem(storageKey) ?? "{}");
  } catch {
    return {};
  }
}

export function AgentPrompts() {
  const query = useQueryClient();
  const [params, setParams] = useSearchParams();
  const [drafts, setDrafts] = useState<Record<string, Draft>>(readDrafts);
  const [notice, setNotice] = useState<{
    title: string;
    revision: number;
  } | null>(null);
  const prompts = useQuery({
    queryKey: ["agent-prompts"],
    queryFn: () => api<Prompt[]>("/agent/prompts"),
  });
  const selected =
    prompts.data?.find((item) => item.key === params.get("task")) ??
    prompts.data?.[0];
  const draft = selected ? drafts[selected.key] : undefined;
  const text = draft?.text ?? selected?.text ?? "";
  const changed = !!selected && text !== selected.text;
  const stale = !!draft && draft.revision !== selected?.revision;
  useEffect(() => {
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(drafts));
    } catch {
      /* Editor still works when browser storage is full. */
    }
  }, [drafts]);
  const save = useMutation({
    mutationFn: (item: Prompt) =>
      api<Prompt>(
        `/agent/prompts/${item.key}`,
        {
          revision: drafts[item.key]?.revision ?? item.revision,
          text: text === item.default_text ? null : text,
        },
        "PUT",
      ),
    onSuccess: (saved) => {
      query.setQueryData<Prompt[]>(["agent-prompts"], (items) =>
        items?.map((item) => (item.key === saved.key ? saved : item)),
      );
      setDrafts((current) => {
        const next = { ...current };
        delete next[saved.key];
        return next;
      });
      setNotice({ title: saved.title, revision: saved.revision });
    },
  });
  function edit(value: string) {
    if (!selected) return;
    setNotice(null);
    save.reset();
    setDrafts((current) => ({
      ...current,
      [selected.key]: {
        text: value,
        revision: current[selected.key]?.revision ?? selected.revision,
      },
    }));
  }
  function discard() {
    if (!selected) return;
    setDrafts((current) => {
      const next = { ...current };
      delete next[selected.key];
      return next;
    });
    save.reset();
    setNotice(null);
  }
  const canSave = changed && !stale && !!text.trim() && !save.isPending;
  return (
    <div className="agent-prompts-page">
      <header className="section-heading">
        <div>
          <div className="eyebrow">{tr("AGENT WORKSPACE")}</div>
          <h1>{tr("Agent prompts")}</h1>
          <p>{tr("Shape how the agent reviews, repairs, and selects.")}</p>
        </div>
        <Link className="button secondary" to="/agent">
          {tr("View Agent Live ↗")}
        </Link>
      </header>
      <p className="prompt-scope">
        {tr(
          "These instructions apply to all movies. Each task attempt keeps a snapshot, so an active task’s batches stay consistent. Save before starting or retrying a task. Completed work is not rerun automatically.",
        )}
      </p>
      {prompts.isPending && <p role="status">{tr("Loading prompts…")}</p>}
      {prompts.error && (
        <p className="error" role="alert">
          {tr(prompts.error.message)}{" "}
          <button onClick={() => prompts.refetch()}>{tr("Retry")}</button>
        </p>
      )}
      {selected && (
        <div className="prompt-workspace">
          <nav
            className="prompt-task-list"
            aria-label={tr("Agent task prompts")}
          >
            {prompts.data?.map((item) => (
              <button
                key={item.key}
                className={selected.key === item.key ? "selected" : ""}
                aria-pressed={selected.key === item.key}
                disabled={save.isPending}
                onClick={() => {
                  setParams({ task: item.key });
                  save.reset();
                  setNotice(null);
                }}
              >
                <span>{tr(item.title)}</span>
                <small>
                  {drafts[item.key] && drafts[item.key].text !== item.text
                    ? tr("Unsaved draft")
                    : item.customized
                      ? tr("Customized")
                      : tr("Default")}
                </small>
              </button>
            ))}
          </nav>
          <section className="prompt-editor">
            <div className="section-heading">
              <div>
                <h2>{tr(selected.title)}</h2>
                <p>{tr(selected.description)}</p>
              </div>
              <span
                className={`badge ${changed ? "needs-input" : "succeeded"}`}
              >
                {changed
                  ? tr("Unsaved")
                  : selected.customized
                    ? tr("Customized")
                    : tr("Default")}
              </span>
            </div>
            <label htmlFor="agent-prompt-text">
              {tr("Instructions sent to the agent")}
            </label>
            <textarea
              id="agent-prompt-text"
              value={text}
              spellCheck={false}
              maxLength={50000}
              disabled={save.isPending}
              onChange={(event) => edit(event.target.value)}
              onKeyDown={(event) => {
                if (
                  (event.ctrlKey || event.metaKey) &&
                  event.key.toLowerCase() === "s"
                ) {
                  event.preventDefault();
                  if (canSave) save.mutate(selected);
                }
              }}
              aria-describedby="agent-prompt-context"
            />
            <div className="prompt-editor-meta">
              <span>
                {text.length.toLocaleString(locale())}{" "}
                {tr("/ 50,000 characters")}
              </span>
              <span>
                {tr("Saved revision ")}
                {selected.revision}
                {selected.updated_at
                  ? ` · ${new Date(selected.updated_at).toLocaleString(locale())}`
                  : tr(" · Built-in instructions")}
              </span>
            </div>
            <p className="muted" id="agent-prompt-context">
              {tr(
                "Movie evidence, cue IDs, images, task parameters, and the required JSON output format are attached automatically. Use plain instructions here; no template variables are needed. Agent Live shows the complete prompt actually sent.",
              )}
            </p>
            {(stale || save.error) && (
              <div className="callout needs-input" role="alert">
                <p>
                  {save.error
                    ? tr(save.error.message)
                    : tr(
                        "A newer version was saved in another window. Your draft has been kept.",
                      )}
                </p>
                <button
                  className="secondary"
                  disabled={prompts.isFetching}
                  onClick={async () => {
                    const result = await prompts.refetch();
                    if (!result.isError) discard();
                  }}
                >
                  {tr("Load saved version")}
                </button>
              </div>
            )}
            <div className="prompt-editor-actions">
              <button disabled={!canSave} onClick={() => save.mutate(selected)}>
                {save.isPending
                  ? tr("Saving…")
                  : text === selected.default_text && selected.customized
                    ? tr("Save default prompt")
                    : tr("Save prompt")}
              </button>
              <button
                className="secondary"
                disabled={!changed || save.isPending}
                onClick={discard}
              >
                {tr("Discard edits")}
              </button>
              <button
                className="text-button"
                disabled={text === selected.default_text || save.isPending}
                onClick={() => edit(selected.default_text)}
              >
                {tr("Restore default")}
              </button>
              <small className="muted">{tr("Ctrl / ⌘ + S to save")}</small>
            </div>
            {notice && (
              <p className="success" role="status">
                {tr(
                  "{title} saved · revision {revision}. New task attempts will use this version.",
                  { title: tr(notice.title), revision: notice.revision },
                )}
              </p>
            )}
            <details className="prompt-default">
              <summary>{tr("Read the built-in prompt")}</summary>
              <pre>{selected.default_text}</pre>
            </details>
            <small className="muted">
              {tr(
                "Unsaved drafts stay in this browser tab when you switch tasks or pages.",
              )}
            </small>
          </section>
        </div>
      )}
    </div>
  );
}
