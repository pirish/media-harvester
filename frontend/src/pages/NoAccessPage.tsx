import type { BootstrapResponse } from "../api/client";

export function NoAccessPage({ bootstrap }: { bootstrap: BootstrapResponse }) {
  return (
    <div className="card centered-card" data-testid="no-access-page">
      <h1>No Permitted Media Workspaces</h1>
      <p>
        You are signed in as <strong>{bootstrap.principal.username ?? "unknown"}</strong>, but your
        account has no role permissions covering the media types enabled on{" "}
        <strong>{bootstrap.instance_id}</strong>.
      </p>
      <p className="instance-badge">
        Contact an instance administrator to grant access to one or more enabled media domains.
      </p>
    </div>
  );
}
