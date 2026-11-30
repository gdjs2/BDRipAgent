import { t as tr, locale } from "./i18n";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./api";

type Connection = {
  available: boolean;
  browser_open?: boolean;
  viewer_active?: boolean;
  cookie_saved?: boolean;
  cookie_valid?: boolean | null;
  last_sync?: string | null;
  last_error?: string | null;
  warning?: string;
};
const viewer =
  "/douban-browser/vnc.html?autoconnect=true&resize=scale&path=douban-browser/websockify";

export function DoubanConnection() {
  const query = useQueryClient();
  const verified = useRef<string | null>(null);
  const [showBrowser, setShowBrowser] = useState(false);
  const [viewerKey, setViewerKey] = useState(0);
  const connection = useQuery({
    queryKey: ["douban-connection"],
    queryFn: () => api<Connection>("/douban/session"),
    refetchInterval: 5000,
  });
  const change = useMutation({
    mutationFn: (action: "start" | "sync" | "finish" | "forget") =>
      api<Connection>(
        action === "forget" ? "/douban/session" : `/douban/session/${action}`,
        {},
        action === "forget" ? "DELETE" : "POST",
      ),
    onSuccess: (result, action) => {
      query.setQueryData(["douban-connection"], result);
      query.invalidateQueries({ queryKey: ["release-description-status"] });
      if (action === "start") {
        setShowBrowser(true);
        setViewerKey((key) => key + 1);
      }
      if (action === "finish" || action === "forget") setShowBrowser(false);
      if (action === "forget") verified.current = null;
    },
  });
  const data = connection.data;
  const mutate = change.mutate;
  useEffect(() => {
    if (
      data?.cookie_saved &&
      data.last_sync &&
      data.last_sync !== verified.current &&
      !change.isPending
    ) {
      verified.current = data.last_sync;
      mutate("sync");
    }
  }, [data?.cookie_saved, data?.last_sync, change.isPending, mutate]);
  const connected = data?.cookie_saved && data.cookie_valid === true;
  const expired = data?.cookie_saved && data.cookie_valid === false;
  const error = connection.error || change.error;
  return (
    <section className="douban-connection">
      <div className="section-heading">
        <h2>{tr("Douban connection")}</h2>
        <span className={`badge ${connected ? "complete" : ""}`}>
          {!data
            ? tr("Loading…")
            : !data.available
              ? tr("Unavailable")
              : connected
                ? tr("Connected")
                : expired
                  ? tr("Login required")
                  : data.cookie_saved
                    ? tr("Session saved")
                    : tr("Not connected")}
        </span>
      </div>
      <p>
        {tr(
          "Log in to Douban in the browser below. Your browser profile is retained on this server, and updated cookies are saved and used for movie descriptions automatically. No copying cookies or restarting services is needed.",
        )}
      </p>
      <p className="muted">
        {tr(
          "Complete any QR, SMS or captcha verification in the login browser. If Douban ends the session, reconnect here to log in again.",
        )}
      </p>
      <div className="screenshot-actions">
        <button
          type="button"
          disabled={!data?.available || change.isPending}
          onClick={() => change.mutate("start")}
        >
          {change.isPending && change.variables === "start"
            ? tr("Opening login…")
            : data?.cookie_saved
              ? tr("Reconnect Douban")
              : tr("Connect Douban")}
        </button>
        <button
          type="button"
          className="secondary"
          disabled={!data?.available || change.isPending}
          onClick={() => change.mutate("sync")}
        >
          {change.isPending && change.variables === "sync"
            ? tr("Checking connection…")
            : tr("Check connection")}
        </button>
        <button
          type="button"
          className="secondary"
          disabled={!data?.available || change.isPending}
          onClick={() => change.mutate("forget")}
        >
          {tr("Forget Douban login")}
        </button>
      </div>
      {data?.last_sync && (
        <p className="muted">
          {tr("Last cookie update: ")}
          {new Date(data.last_sync).toLocaleString(locale())}
        </p>
      )}
      {expired && (
        <p className="attention-text" role="status">
          {tr("The saved Douban login has expired. Reconnect to refresh it.")}
        </p>
      )}
      {(error || data?.warning || data?.last_error) && (
        <p className="error" role="alert">
          {error?.message || data?.warning || data?.last_error}
        </p>
      )}
      {showBrowser && data?.viewer_active && (
        <div className="douban-login-viewer">
          <div className="section-heading">
            <p>
              {tr("Log in to Douban here. Cookies are saved automatically.")}
            </p>
            <button
              type="button"
              className="secondary"
              disabled={change.isPending}
              onClick={() => change.mutate("finish")}
            >
              {tr("Done")}
            </button>
          </div>
          <p>
            <a href={viewer} target="_blank" rel="noreferrer">
              {tr("Open login browser in a new tab ↗")}
            </a>
          </p>
          <iframe
            key={viewerKey}
            src={viewer}
            title={tr("Douban login browser")}
            referrerPolicy="no-referrer"
            allow="clipboard-read; clipboard-write"
          />
        </div>
      )}
      {showBrowser && !data?.viewer_active && data?.available && (
        <p role="status">
          {tr(
            "The login viewer has closed. Use Reconnect Douban to open it again.",
          )}
        </p>
      )}
    </section>
  );
}
