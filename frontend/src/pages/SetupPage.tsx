import { type FormEvent, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { apiClient, type BootstrapResponse } from "../api/client";

export function SetupPage({ bootstrap }: { bootstrap: BootstrapResponse }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      await apiClient.completeSetup(username, password);
      await queryClient.invalidateQueries({ queryKey: ["bootstrap"] });
      navigate("/");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Setup failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card centered-card">
      <h1>Initial Administrator Setup</h1>
      <p>
        Configure the initial administrator account for <strong>{bootstrap.instance_name}</strong>{" "}
        (<code>{bootstrap.instance_id}</code>). This setup screen locks permanently after creation.
      </p>
      <form onSubmit={handleSubmit} className="form-stack">
        <label className="form-stack">
          <span>Admin Username</span>
          <input
            className="input"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            required
            minLength={2}
          />
        </label>
        <label className="form-stack">
          <span>Admin Password (min 8 characters)</span>
          <input
            type="password"
            className="input"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
            minLength={8}
          />
        </label>
        {error ? <p role="alert">{error}</p> : null}
        <button type="submit" className="btn" disabled={busy}>
          {busy ? "Creating Administrator..." : "Create Administrator"}
        </button>
      </form>
    </div>
  );
}
