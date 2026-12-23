import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient, type BootstrapResponse, type MediaType, type Role } from "../api/client";
import { ChatOpsPanel } from "../components/ChatOpsPanel";
import { FleetSyncPanel } from "../components/FleetSyncPanel";
import { MediaCronIntegrationPanel } from "../components/MediaCronIntegrationPanel";
import { NotificationsPanel } from "../components/NotificationsPanel";
import { SecretField } from "../components/SecretField";

export function SettingsPage({ bootstrap }: { bootstrap: BootstrapResponse }) {
  const queryClient = useQueryClient();

  const coreSettings = useQuery({
    queryKey: ["settings", "core"],
    queryFn: () => apiClient.fetchScopedSettings("core"),
  });
  const usersQuery = useQuery({
    queryKey: ["users"],
    queryFn: () => apiClient.fetchUsers(),
  });
  const apiKeysQuery = useQuery({
    queryKey: ["apiKeys"],
    queryFn: () => apiClient.fetchApiKeys(),
  });

  const [siteTitle, setSiteTitle] = useState("");
  const [webhookSecret, setWebhookSecret] = useState("");
  const [newKeyLabel, setNewKeyLabel] = useState("");
  const [revealedKey, setRevealedKey] = useState<string | null>(null);

  const [newUsername, setNewUsername] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState<Role>("curator");
  const [selectedMedia, setSelectedMedia] = useState<MediaType[]>(
    bootstrap.enabled_media_types.slice(0, 1),
  );

  const saveCoreMutation = useMutation({
    mutationFn: () =>
      apiClient.upsertScopedSettings("core", [
        ...(siteTitle ? [{ key: "display_banner", value: siteTitle }] : []),
        ...(webhookSecret
          ? [{ key: "core_webhook_secret", value: webhookSecret, is_secret: true }]
          : []),
      ]),
    onSuccess: () => {
      setWebhookSecret("");
      void queryClient.invalidateQueries({ queryKey: ["settings", "core"] });
    },
  });

  const createKeyMutation = useMutation({
    mutationFn: () => apiClient.createApiKey({ label: newKeyLabel }),
    onSuccess: (created) => {
      setNewKeyLabel("");
      setRevealedKey(created.raw_key);
      void queryClient.invalidateQueries({ queryKey: ["apiKeys"] });
    },
  });

  const rotateKeyMutation = useMutation({
    mutationFn: (keyId: string) => apiClient.rotateApiKey(keyId),
    onSuccess: (rotated) => {
      setRevealedKey(rotated.raw_key);
      void queryClient.invalidateQueries({ queryKey: ["apiKeys"] });
    },
  });

  const createUserMutation = useMutation({
    mutationFn: () =>
      apiClient.createUser({
        username: newUsername,
        password: newPassword,
        role: newRole,
        allowed_media_types: newRole === "admin" ? null : selectedMedia,
      }),
    onSuccess: () => {
      setNewUsername("");
      setNewPassword("");
      void queryClient.invalidateQueries({ queryKey: ["users"] });
    },
  });

  const handleCoreSubmit = (e: FormEvent) => {
    e.preventDefault();
    saveCoreMutation.mutate();
  };

  return (
    <section>
      <h1>Core Settings &amp; Access Control</h1>

      <div className="card">
        <h2>Core Instance Settings</h2>
        <form onSubmit={handleCoreSubmit} className="form-stack">
          <label className="form-stack">
            <span>Instance Banner</span>
            <input
              className="input"
              value={siteTitle}
              onChange={(e) => setSiteTitle(e.target.value)}
              placeholder="Optional homelab banner"
            />
          </label>
          <SecretField
            id="core-webhook-secret"
            label="Core Webhook Secret"
            hasValue={Boolean(
              coreSettings.data?.find((s) => s.key === "core_webhook_secret")?.has_value,
            )}
            onChange={setWebhookSecret}
          />
          <div>
            <button type="submit" className="btn">
              Save Core Settings
            </button>
          </div>
        </form>
      </div>

      <div className="card">
        <h2>Rotatable API Keys</h2>
        {revealedKey ? (
          <p role="status">
            New API key (shown once): <code>{revealedKey}</code>
          </p>
        ) : null}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            if (newKeyLabel.trim()) createKeyMutation.mutate();
          }}
          className="form-stack"
          style={{ marginBottom: "1rem" }}
        >
          <input
            className="input"
            placeholder="Key label (e.g. Prowlarr Sync)"
            value={newKeyLabel}
            onChange={(e) => setNewKeyLabel(e.target.value)}
          />
          <div>
            <button type="submit" className="btn">
              Create API Key
            </button>
          </div>
        </form>
        <table>
          <thead>
            <tr>
              <th>Label</th>
              <th>Prefix</th>
              <th>Role</th>
              <th>Status</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {(apiKeysQuery.data ?? []).map((key) => (
              <tr key={key.key_id}>
                <td>{key.label}</td>
                <td>
                  <code>{key.key_prefix}…</code>
                </td>
                <td>{key.role}</td>
                <td>{key.is_revoked ? "Revoked" : "Active"}</td>
                <td>
                  {!key.is_revoked ? (
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => rotateKeyMutation.mutate(key.key_id)}
                    >
                      Rotate
                    </button>
                  ) : null}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="card">
        <h2>Users &amp; RBAC Role Bindings</h2>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            createUserMutation.mutate();
          }}
          className="form-stack"
          style={{ marginBottom: "1rem" }}
        >
          <input
            className="input"
            placeholder="Username"
            value={newUsername}
            onChange={(e) => setNewUsername(e.target.value)}
            required
          />
          <input
            type="password"
            className="input"
            placeholder="Password (min 8 chars)"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            required
            minLength={8}
          />
          <select
            className="input"
            value={newRole}
            onChange={(e) => setNewRole(e.target.value as Role)}
          >
            <option value="admin">admin</option>
            <option value="curator">curator</option>
            <option value="readonly">readonly</option>
          </select>
          {newRole !== "admin" ? (
            <div>
              {bootstrap.enabled_media_types.map((mt) => (
                <label key={mt} style={{ marginRight: "0.75rem" }}>
                  <input
                    type="checkbox"
                    checked={selectedMedia.includes(mt)}
                    onChange={(e) =>
                      setSelectedMedia((prev) =>
                        e.target.checked ? [...prev, mt] : prev.filter((x) => x !== mt),
                      )
                    }
                  />{" "}
                  {mt}
                </label>
              ))}
            </div>
          ) : null}
          <div>
            <button type="submit" className="btn">
              Add User
            </button>
          </div>
        </form>
        <table>
          <thead>
            <tr>
              <th>Username</th>
              <th>Source</th>
              <th>Role</th>
              <th>Allowed Media Types</th>
            </tr>
          </thead>
          <tbody>
            {(usersQuery.data ?? []).map((u) => (
              <tr key={u.user_id}>
                <td>{u.username}</td>
                <td>{u.auth_source}</td>
                <td>{u.role}</td>
                <td>{u.allowed_media_types.join(", ") || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <NotificationsPanel
        enabledMediaTypes={bootstrap.enabled_media_types}
        isAdmin={!bootstrap.rbac_enabled || bootstrap.principal.role === "admin"}
        canMutate={!bootstrap.rbac_enabled || bootstrap.principal.role !== "readonly"}
      />

      {(!bootstrap.rbac_enabled || bootstrap.principal.role === "admin") && (
        <>
          <ChatOpsPanel enabledMediaTypes={bootstrap.enabled_media_types} />
          <MediaCronIntegrationPanel />
          <FleetSyncPanel />
        </>
      )}
    </section>
  );
}
