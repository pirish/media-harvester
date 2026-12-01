import { lazy, Suspense, useMemo } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { apiClient, type BootstrapResponse, type WorkspaceDescriptor } from "./api/client";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { ShellLayout } from "./components/ShellLayout";
import { LoginPage } from "./pages/LoginPage";
import { NoAccessPage } from "./pages/NoAccessPage";
import { PluginsPage } from "./pages/PluginsPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SetupPage } from "./pages/SetupPage";
import { SystemStatusPage } from "./pages/SystemStatusPage";
import { WORKSPACE_LOADERS } from "./workspaces/registry";

function defaultWorkspacePath(bootstrap: BootstrapResponse): string {
  if (bootstrap.workspaces.length === 0) {
    return bootstrap.principal.role === "admin" ? "/system" : "/no-access";
  }
  try {
    const saved = window.localStorage.getItem(`mh:lastWorkspace:${bootstrap.instance_id}`);
    if (saved && bootstrap.workspaces.some((w) => w.workspace_path === saved)) {
      return saved;
    }
  } catch {
    // ignore storage failures
  }
  return bootstrap.workspaces[0].workspace_path;
}

function ActiveAppRoutes({ bootstrap }: { bootstrap: BootstrapResponse }) {
  const location = useLocation();

  // Lazily create React.lazy components ONLY for enabled & permitted workspaces
  const lazyWorkspaces = useMemo(() => {
    return bootstrap.workspaces.map((ws) => ({
      workspace: ws,
      Component: lazy(WORKSPACE_LOADERS[ws.media_type]),
    }));
  }, [bootstrap.workspaces]);

  const activeWorkspace: WorkspaceDescriptor | null =
    bootstrap.workspaces.find((ws) => location.pathname.startsWith(ws.workspace_path)) ??
    (bootstrap.instance_mode === "single" ? bootstrap.workspaces[0] ?? null : null);

  const isAdmin = !bootstrap.rbac_enabled || bootstrap.principal.role === "admin";

  return (
    <Routes>
      <Route
        path="/setup"
        element={
          bootstrap.setup_required ? <SetupPage bootstrap={bootstrap} /> : <Navigate to="/" replace />
        }
      />
      <Route
        path="/login"
        element={
          bootstrap.setup_required ? (
            <Navigate to="/setup" replace />
          ) : bootstrap.principal.authenticated ? (
            <Navigate to="/" replace />
          ) : (
            <LoginPage bootstrap={bootstrap} />
          )
        }
      />
      <Route
        path="/no-access"
        element={
          <ProtectedRoute bootstrap={bootstrap}>
            <NoAccessPage bootstrap={bootstrap} />
          </ProtectedRoute>
        }
      />
      <Route
        path="/"
        element={
          <ProtectedRoute bootstrap={bootstrap} requireWorkspace>
            <Navigate to={defaultWorkspacePath(bootstrap)} replace />
          </ProtectedRoute>
        }
      />
      {lazyWorkspaces.map(({ workspace, Component }) => (
        <Route
          key={workspace.media_type}
          path={`${workspace.workspace_path}/*`}
          element={
            <ProtectedRoute bootstrap={bootstrap} requireWorkspace>
              <ShellLayout bootstrap={bootstrap} activeWorkspace={workspace}>
                <Suspense fallback={<p>Loading {workspace.display_name} workspace...</p>}>
                  <Component workspace={workspace} isAdmin={isAdmin} />
                </Suspense>
              </ShellLayout>
            </ProtectedRoute>
          }
        />
      ))}
      <Route
        path="/plugins"
        element={
          <ProtectedRoute bootstrap={bootstrap}>
            <ShellLayout bootstrap={bootstrap} activeWorkspace={activeWorkspace}>
              <PluginsPage bootstrap={bootstrap} />
            </ShellLayout>
          </ProtectedRoute>
        }
      />
      <Route
        path="/system"
        element={
          <ProtectedRoute bootstrap={bootstrap}>
            <ShellLayout bootstrap={bootstrap} activeWorkspace={activeWorkspace}>
              <SystemStatusPage bootstrap={bootstrap} />
            </ShellLayout>
          </ProtectedRoute>
        }
      />
      <Route
        path="/settings"
        element={
          <ProtectedRoute bootstrap={bootstrap}>
            <ShellLayout bootstrap={bootstrap} activeWorkspace={activeWorkspace}>
              <SettingsPage bootstrap={bootstrap} />
            </ShellLayout>
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export function App() {
  const bootstrapQuery = useQuery({
    queryKey: ["bootstrap"],
    queryFn: () => apiClient.fetchBootstrap(),
    retry: false,
  });

  if (bootstrapQuery.isLoading) {
    return <p style={{ padding: "2rem" }}>Booting Media Harvester...</p>;
  }
  if (bootstrapQuery.isError || !bootstrapQuery.data) {
    return (
      <div className="card centered-card">
        <h1>Unable to Reach Media Harvester</h1>
        <p>{bootstrapQuery.error instanceof Error ? bootstrapQuery.error.message : "Unknown error"}</p>
      </div>
    );
  }

  return <ActiveAppRoutes bootstrap={bootstrapQuery.data} />;
}
