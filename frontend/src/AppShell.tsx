import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { version } from "../package.json";
import { Icon, type IconName } from "./Icon";
import { PreferencesControls } from "./PreferencesControls";
import { t as tr } from "./i18n";

const navigation: {
  to: string;
  label: string;
  icon: IconName;
  end?: boolean;
}[] = [
  { to: "/", label: "Library", icon: "library", end: true },
  { to: "/incoming", label: "Incoming files", icon: "incoming" },
  { to: "/queue", label: "Queue", icon: "queue" },
  { to: "/agent", label: "Agent Live", icon: "agent", end: true },
];
const configuration: typeof navigation = [
  { to: "/agent/prompts", label: "Agent prompts", icon: "prompts" },
  { to: "/system", label: "System settings", icon: "settings" },
];

export function AppShell({
  children,
  onSignOut,
}: {
  children: ReactNode;
  onSignOut: () => void;
}) {
  const { pathname } = useLocation();
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(false), [pathname]);
  useEffect(() => {
    if (!open) return;
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") setOpen(false);
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [open]);
  const current = [...navigation, ...configuration].find((item) =>
    item.end ? pathname === item.to : pathname.startsWith(item.to),
  );
  const label =
    current?.label ??
    (pathname === "/new" ? "New movie job" : "Movie workspace");
  const links = (items: typeof navigation) =>
    items.map((item) => (
      <NavLink
        key={item.to}
        to={item.to}
        end={item.end}
        onClick={() => setOpen(false)}
      >
        <Icon name={item.icon} />
        <span>{tr(item.label)}</span>
      </NavLink>
    ));
  return (
    <div className={`app-shell ${open ? "navigation-open" : ""}`}>
      <a className="skip-link" href="#workspace-content">
        {tr("Skip to content")}
      </a>
      {open && (
        <button
          className="navigation-backdrop"
          type="button"
          aria-label={tr("Close navigation")}
          onClick={() => setOpen(false)}
        />
      )}
      <aside
        className="app-sidebar"
        id="workspace-navigation"
        aria-label={tr("Workspace navigation")}
      >
        <Link className="brand" to="/">
          <span className="brand-icon">
            <Icon name="film" size={21} />
          </span>
          <span>
            BDRip <b>Agent</b>
          </span>
        </Link>
        <Link className="button sidebar-create" to="/new">
          <Icon name="plus" />
          {tr("New movie job")}
        </Link>
        <div className="nav-label">{tr("Workspace")}</div>
        <nav className="sidebar-navigation" aria-label={tr("Workspace")}>
          {links(navigation)}
        </nav>
        <div className="nav-label configuration-label">
          {tr("Configuration")}
        </div>
        <nav className="sidebar-navigation" aria-label={tr("Configuration")}>
          {links(configuration)}
        </nav>
        <div className="sidebar-foot">
          <PreferencesControls compact />
          <div className="server-identity">
            <Icon name="system" size={16} />
            <span>
              {tr("Self-hosted encoding")}
              <small>{tr("Your media. Your workspace.")}</small>
            </span>
          </div>
          <button className="text-button sign-out" onClick={onSignOut}>
            <Icon name="logout" size={16} />
            {tr("Sign out")}
          </button>
        </div>
      </aside>
      <div className="workspace-shell">
        <div className="workspace-bar">
          <div className="workspace-location">
            <button
              className="navigation-toggle secondary"
              type="button"
              aria-label={tr(open ? "Close navigation" : "Open navigation")}
              aria-expanded={open}
              aria-controls="workspace-navigation"
              onClick={() => setOpen((value) => !value)}
            >
              <Icon name={open ? "close" : "menu"} />
            </button>
            <Link to="/">{tr("Workspace")}</Link>
            <Icon name="chevron" size={13} />
            <span>{tr(label)}</span>
          </div>
          <span className="workspace-edition">v{version}</span>
        </div>
        <main id="workspace-content" tabIndex={-1}>
          {children}
        </main>
      </div>
    </div>
  );
}
