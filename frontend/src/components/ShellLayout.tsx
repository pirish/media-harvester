import { type ReactNode, useEffect } from "react";
import { NavLink, useLocation, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import {
  apiClient,
  type BootstrapResponse,
  type WorkspaceDescriptor,
} from "../api/client";
import { useSystemEvents } from "../api/events";
import { PeerSwitcher } from "./PeerSwitcher";

interface ShellLayoutProps {
  bootstrap: BootstrapResponse;
  activeWorkspace: WorkspaceDescriptor | null;
  children: ReactNode;
}

export function ShellLayout({ bootstrap, activeWorkspace, children }: ShellLayoutProps) {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  useSystemEvents(bootstrap.principal.authenticated);

  const effectiveAccent = activeWorkspace?.accent_color ?? bootstrap.workspaces[0]?.accent_color ?? "#f59e0b";

  useEffect(() => {
    document.documentElement.style.setProperty("--accent-primary", effectiveAccent);
    if (activeWorkspace) {
      try {
        window.localStorage.setItem(
          `mh:lastWorkspace:${bootstrap.instance_id}`,
          activeWorkspace.workspace_path,
        );
      } catch {
        // ignore storage restrictions
      }
    }
  }, [effectiveAccent, activeWorkspace, bootstrap.instance_id]);

  const isAdmin = !bootstrap.rbac_enabled || bootstrap.principal.role === "admin";
  const showSwitcher = bootstrap.instance_mode === "multi" && bootstrap.workspaces.length > 1;

  const handleLogout = async () => {
    await apiClient.logout();
    await queryClient.invalidateQueries({ queryKey: ["bootstrap"] });
    navigate("/login");
  };

  return (
    <div className="app-shell" data-accent={activeWorkspace?.accent_name ?? "default"}>
      <aside className="sidebar">
        <div className="brand-header">
          <div className="brand-title">{bootstrap.instance_name}</div>
          <div className="instance-badge" data-testid="instance-identity">
            {bootstrap.instance_id} &middot; {bootstrap.instance_mode}
          </div>
        </div>

        {showSwitcher ? (
          <nav aria-label="Media Workspaces" className="switcher" data-testid="workspace-switcher">
            <small>Workspaces</small>
            {bootstrap.workspaces.map((ws) => (
              <NavLink
                key={ws.media_type}
                to={ws.workspace_path}
                className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
              >
                <span className="nav-dot" style={{ background: ws.accent_color }} />
                <span>{ws.display_name}</span>
              </NavLink>
            ))}
          </nav>
        ) : activeWorkspace ? (
          <div className="switcher" data-testid="single-workspace-banner">
            <span className="nav-link active">
              <span className="nav-dot" style={{ background: activeWorkspace.accent_color }} />
              <span>{activeWorkspace.display_name}</span>
            </span>
          </div>
        ) : null}

        {bootstrap.has_peers ? <PeerSwitcher /> : null}

        <nav aria-label="System" className="switcher">
          <small>Platform</small>
          <NavLink
            to="/plugins"
            className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
          >
            Plugins
          </NavLink>
          <NavLink
            to="/system"
            className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
          >
            System &amp; Tasks
          </NavLink>
          {isAdmin ? (
            <NavLink
              to="/settings"
              className={({ isActive }) => `nav-link${isActive ? " active" : ""}`}
            >
              Core Settings &amp; Access
            </NavLink>
          ) : null}
        </nav>

        <div style={{ marginTop: "auto" }}>
          <div className="instance-badge" style={{ marginBottom: "0.5rem" }}>
            {bootstrap.principal.username ?? "anonymous"} ({bootstrap.principal.role ?? "guest"})
            {location.pathname ? null : null}
          </div>
          {bootstrap.auth_mode !== "none" ? (
            <button type="button" className="btn btn-secondary" onClick={handleLogout}>
              Sign out
            </button>
          ) : null}
        </div>
      </aside>
      <main className="main-content">{children}</main>
    </div>
  );
}
