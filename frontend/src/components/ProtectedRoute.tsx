import type { ReactNode } from "react";
import { Navigate } from "react-router-dom";
import type { BootstrapResponse } from "../api/client";

interface ProtectedRouteProps {
  bootstrap: BootstrapResponse;
  requireWorkspace?: boolean;
  children: ReactNode;
}

export function ProtectedRoute({
  bootstrap,
  requireWorkspace = false,
  children,
}: ProtectedRouteProps) {
  if (bootstrap.setup_required) {
    return <Navigate to="/setup" replace />;
  }
  if (!bootstrap.principal.authenticated) {
    return <Navigate to="/login" replace />;
  }
  if (
    requireWorkspace &&
    bootstrap.workspaces.length === 0 &&
    bootstrap.principal.role !== "admin"
  ) {
    return <Navigate to="/no-access" replace />;
  }
  return <>{children}</>;
}
