import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { MediaType, Role } from "../api/client";
import { chatopsApi } from "../api/chatops";

export function ChatOpsPanel({ enabledMediaTypes }: { enabledMediaTypes: MediaType[] }) {
  const queryClient = useQueryClient();

  const statusQuery = useQuery({
    queryKey: ["chatops", "status"],
    queryFn: () => chatopsApi.getStatus(),
  });
  const sendersQuery = useQuery({
    queryKey: ["chatops", "senders"],
    queryFn: () => chatopsApi.listSenders(),
  });
  const auditQuery = useQuery({
    queryKey: ["chatops", "audit"],
    queryFn: () => chatopsApi.listAudit(30),
  });

  const [selectedInstanceId, setSelectedInstanceId] = useState("");
  const [externalUserId, setExternalUserId] = useState("");
  const [allowedChatId, setAllowedChatId] = useState("");
  const [displayLabel, setDisplayLabel] = useState("");
  const [role, setRole] = useState<Role>("curator");
  const [selectedDomains, setSelectedDomains] = useState<MediaType[]>([]);
  const [formError, setFormError] = useState<string | null>(null);

  const instances = statusQuery.data?.instances ?? [];
  const effectiveInstanceId = selectedInstanceId || instances[0]?.instance_id || "";

  const createMutation = useMutation({
    mutationFn: () =>
      chatopsApi.createSender({
        instance_id: effectiveInstanceId,
        external_user_id: externalUserId.trim(),
        allowed_chat_id: allowedChatId.trim() || null,
        display_label: displayLabel.trim(),
        role,
        allowed_media_types: selectedDomains,
        enabled: true,
      }),
    onSuccess: () => {
      setExternalUserId("");
      setAllowedChatId("");
      setDisplayLabel("");
      setFormError(null);
      void queryClient.invalidateQueries({ queryKey: ["chatops"] });
    },
    onError: (err: Error) => {
      setFormError(err.message);
    },
  });

  const toggleMutation = useMutation({
    mutationFn: ({ senderId, enabled }: { senderId: string; enabled: boolean }) =>
      chatopsApi.updateSender(senderId, { enabled }),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["chatops"] });
    },
  });

  const deleteMutation = useMutation({
    mutationFn: (senderId: string) => chatopsApi.deleteSender(senderId),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["chatops"] });
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!effectiveInstanceId || !externalUserId.trim()) {
      setFormError("Select a Telegram, WhatsApp, or IRC target and enter a sender identity.");
      return;
    }
    createMutation.mutate();
  };

  const toggleDomain = (mt: MediaType) => {
    setSelectedDomains((prev) =>
      prev.includes(mt) ? prev.filter((item) => item !== mt) : [...prev, mt],
    );
  };

  return (
    <div className="card" data-testid="chatops-panel">
      <h2>Chat Commands (Telegram, WhatsApp &amp; IRC)</h2>
      <p className="muted">
        Authorize specific Telegram user IDs, WhatsApp E.164 phone numbers, or IRC accounts
        (<code>account:name</code> / <code>nick!user@host</code>) to run off-network slash and bot
        commands.
      </p>

      {instances.length === 0 ? (
        <p className="muted">
          No Telegram, WhatsApp, or IRC notification targets configured yet. Add one under
          Notifications above and enable interactive commands.
        </p>
      ) : (
        <>
          <h3>Configured Chat Targets &amp; Listeners</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Target</th>
                <th>Platform</th>
                <th>Transport</th>
                <th>Commands</th>
                <th>Listener / Webhook</th>
                <th>Authorized Senders</th>
              </tr>
            </thead>
            <tbody>
              {instances.map((inst) => (
                <tr key={inst.instance_id}>
                  <td>{inst.display_name}</td>
                  <td>{inst.platform}</td>
                  <td>
                    <code>{inst.transport}</code>
                  </td>
                  <td>{inst.enable_commands ? "Enabled" : "Notify Only"}</td>
                  <td>
                    {inst.webhook_path ? (
                      <code>{inst.webhook_path}</code>
                    ) : inst.listener_active ? (
                      "Active"
                    ) : (
                      "Idle"
                    )}
                  </td>
                  <td>{inst.authorized_sender_count}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <h3>Authorize Chat Sender</h3>
          <form onSubmit={handleSubmit} className="form-stack">
            <label className="form-stack">
              <span>Chat Target</span>
              <select
                className="input"
                aria-label="Chat Target"
                value={effectiveInstanceId}
                onChange={(e) => setSelectedInstanceId(e.target.value)}
              >
                {instances.map((inst) => (
                  <option key={inst.instance_id} value={inst.instance_id}>
                    {inst.display_name} ({inst.platform})
                  </option>
                ))}
              </select>
            </label>
            <label className="form-stack">
              <span>Sender Identity</span>
              <input
                className="input"
                aria-label="Sender Identity"
                value={externalUserId}
                onChange={(e) => setExternalUserId(e.target.value)}
                placeholder="123456789 | +15551234567 | account:alice"
              />
            </label>
            <label className="form-stack">
              <span>Allowed Chat / Channel (Optional)</span>
              <input
                className="input"
                aria-label="Allowed Chat or Channel"
                value={allowedChatId}
                onChange={(e) => setAllowedChatId(e.target.value)}
                placeholder="Leave blank for any DM/channel, or e.g. #homelab-media"
              />
            </label>
            <label className="form-stack">
              <span>Label</span>
              <input
                className="input"
                aria-label="Sender Label"
                value={displayLabel}
                onChange={(e) => setDisplayLabel(e.target.value)}
                placeholder="Alice (Mobile)"
              />
            </label>
            <label className="form-stack">
              <span>Role</span>
              <select
                className="input"
                aria-label="Sender Role"
                value={role}
                onChange={(e) => setRole(e.target.value as Role)}
              >
                <option value="readonly">readonly (status, queue, wanted, calendar)</option>
                <option value="curator">curator (+ search &amp; add)</option>
                <option value="admin">admin (+ rss, missing, sync, retry)</option>
              </select>
            </label>
            <div>
              <span>Allowed Media Domains (empty = all enabled): </span>
              {enabledMediaTypes.map((mt) => (
                <label key={mt} style={{ marginRight: "0.75rem" }}>
                  <input
                    type="checkbox"
                    checked={selectedDomains.includes(mt)}
                    onChange={() => toggleDomain(mt)}
                  />{" "}
                  {mt}
                </label>
              ))}
            </div>
            {formError && <p className="error">{formError}</p>}
            <div>
              <button type="submit" className="btn" disabled={createMutation.isPending}>
                Add Authorized Sender
              </button>
            </div>
          </form>

          <h3>Authorized Senders</h3>
          <table className="table">
            <thead>
              <tr>
                <th>Label</th>
                <th>Platform</th>
                <th>Identity</th>
                <th>Role</th>
                <th>Domains</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {(sendersQuery.data ?? []).map((s) => (
                <tr key={s.sender_id}>
                  <td>{s.display_label || "—"}</td>
                  <td>{s.platform}</td>
                  <td>
                    <code>{s.external_user_id}</code>
                  </td>
                  <td>{s.role}</td>
                  <td>{s.allowed_media_types.join(", ") || "All enabled"}</td>
                  <td>{s.enabled ? "Enabled" : "Disabled"}</td>
                  <td>
                    <button
                      type="button"
                      className="btn"
                      onClick={() =>
                        toggleMutation.mutate({ senderId: s.sender_id, enabled: !s.enabled })
                      }
                    >
                      {s.enabled ? "Disable" : "Enable"}
                    </button>{" "}
                    <button
                      type="button"
                      className="btn"
                      onClick={() => deleteMutation.mutate(s.sender_id)}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <h3>Recent Command Audit Log</h3>
      <table className="table">
        <thead>
          <tr>
            <th>Platform</th>
            <th>Sender</th>
            <th>Command</th>
            <th>Status</th>
            <th>Summary</th>
          </tr>
        </thead>
        <tbody>
          {(auditQuery.data ?? []).length === 0 ? (
            <tr>
              <td colSpan={5} className="muted">
                No chat commands recorded yet.
              </td>
            </tr>
          ) : (
            (auditQuery.data ?? []).map((entry) => (
              <tr key={entry.audit_id}>
                <td>{entry.platform}</td>
                <td>{entry.sender_ref}</td>
                <td>
                  <code>{entry.command}</code>
                </td>
                <td>{entry.status}</td>
                <td>{entry.summary}</td>
              </tr>
            ))
          )}
        </tbody>
      </table>
    </div>
  );
}
