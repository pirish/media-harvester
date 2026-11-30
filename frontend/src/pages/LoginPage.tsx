import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { apiClient, type BootstrapResponse } from "../api/client";

export function LoginPage({ bootstrap }: { bootstrap: BootstrapResponse }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showBreakGlass, setShowBreakGlass] = useState(!bootstrap.oidc_enabled);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await apiClient.login(username, password);
      await queryClient.invalidateQueries({ queryKey: ["bootstrap"] });
      navigate("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card centered-card">
      <h1>Sign In — {bootstrap.instance_name}</h1>
      <p className="instance-badge">Instance: {bootstrap.instance_id}</p>

      {bootstrap.oidc_enabled ? (
        <div className="form-stack" style={{ marginBottom: "1rem" }}>
          <a href="/api/v1/auth/oidc/login" className="btn" style={{ textAlign: "center" }}>
            Sign in with Single Sign-On (OIDC)
          </a>
          {bootstrap.local_admin_fallback_enabled ? (
            <button
              type="button"
              className="btn btn-secondary"
              onClick={() => setShowBreakGlass((prev) => !prev)}
            >
              {showBreakGlass ? "Hide Local Admin Fallback" : "Local Break-Glass Admin Sign-In"}
            </button>
          ) : null}
        </div>
      ) : null}

      {showBreakGlass ? (
        <form onSubmit={handleSubmit} className="form-stack">
          <label className="form-stack">
            <span>Username</span>
            <input
              className="input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              required
            />
          </label>
          <label className="form-stack">
            <span>Password</span>
            <input
              type="password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
            />
          </label>
          {error ? <p role="alert">{error}</p> : null}
          <button type="submit" className="btn" disabled={busy}>
            {busy ? "Signing in..." : "Sign In"}
          </button>
        </form>
      ) : null}
    </div>
  );
}
