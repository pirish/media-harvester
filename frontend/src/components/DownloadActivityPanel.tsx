import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  apiClient,
  type BlocklistEntry,
  type DelayProfile,
  type DownloadProtocol,
  type MediaType,
  type TrackedDownload,
} from "../api/client";

interface DownloadActivityPanelProps {
  mediaType: MediaType;
  displayName: string;
}

function formatEta(etaSeconds: number | null): string {
  if (etaSeconds == null || etaSeconds < 0) return "—";
  if (etaSeconds < 60) return `${etaSeconds}s`;
  const mins = Math.floor(etaSeconds / 60);
  if (mins < 60) return `${mins}m`;
  const hrs = Math.floor(mins / 60);
  const remMins = mins % 60;
  return `${hrs}h ${remMins}m`;
}

export function DownloadActivityPanel({ mediaType, displayName }: DownloadActivityPanelProps) {
  const queryClient = useQueryClient();
  const [banner, setBanner] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Per-row manual removal options
  const [removeBlocklist, setRemoveBlocklist] = useState(true);
  const [removeSearch, setRemoveSearch] = useState(false);
  const [removeDeleteFiles, setRemoveDeleteFiles] = useState(false);

  // New delay profile form state
  const [dpName, setDpName] = useState("");
  const [dpPreferred, setDpPreferred] = useState<DownloadProtocol>("usenet");
  const [dpUsenetDelay, setDpUsenetDelay] = useState("0");
  const [dpTorrentDelay, setDpTorrentDelay] = useState("15");
  const [dpTags, setDpTags] = useState("");
  const [dpPriority, setDpPriority] = useState("10");

  const queueQuery = useQuery({
    queryKey: ["queue", mediaType],
    queryFn: async (): Promise<TrackedDownload[]> => {
      try {
        const res = await apiClient.fetchMediaQueue(mediaType, false);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });

  const blocklistQuery = useQuery({
    queryKey: ["blocklist", mediaType],
    queryFn: async (): Promise<BlocklistEntry[]> => {
      try {
        const res = await apiClient.fetchMediaBlocklist(mediaType);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });

  const delayProfilesQuery = useQuery({
    queryKey: ["delayProfiles", mediaType],
    queryFn: async (): Promise<DelayProfile[]> => {
      try {
        const res = await apiClient.fetchMediaDelayProfiles(mediaType);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });

  const syncMutation = useMutation({
    mutationFn: () => apiClient.syncMediaQueue(mediaType),
    onSuccess: (res) => {
      setErrorMsg(null);
      setBanner(
        `Synced ${res.clients_polled} client(s): ${res.completed_ready} ready, ${res.failed_handled} failed, ${res.orphans_detected} orphan(s).`,
      );
      void queryClient.invalidateQueries({ queryKey: ["queue", mediaType] });
      void queryClient.invalidateQueries({ queryKey: ["blocklist", mediaType] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Queue sync failed");
    },
  });

  const removeQueueMutation = useMutation({
    mutationFn: (downloadId: string) =>
      apiClient.removeMediaQueueItem(mediaType, downloadId, {
        blocklist: removeBlocklist,
        search_for_replacement: removeSearch,
        delete_files: removeDeleteFiles,
      }),
    onSuccess: () => {
      setErrorMsg(null);
      setBanner("Download removed from queue.");
      void queryClient.invalidateQueries({ queryKey: ["queue", mediaType] });
      void queryClient.invalidateQueries({ queryKey: ["blocklist", mediaType] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Failed to remove download");
    },
  });

  const deleteBlocklistMutation = useMutation({
    mutationFn: (entryId: string) => apiClient.deleteMediaBlocklistEntry(mediaType, entryId),
    onSuccess: () => {
      setErrorMsg(null);
      setBanner("Blocklist entry removed.");
      void queryClient.invalidateQueries({ queryKey: ["blocklist", mediaType] });
    },
  });

  const createDelayProfileMutation = useMutation({
    mutationFn: () =>
      apiClient.createMediaDelayProfile(mediaType, {
        name: dpName.trim(),
        order_index: Number.parseInt(dpPriority || "10", 10),
        preferred_protocol: dpPreferred,
        usenet_delay_minutes: Number.parseInt(dpUsenetDelay || "0", 10),
        torrent_delay_minutes: Number.parseInt(dpTorrentDelay || "0", 10),
        tags: dpTags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        enabled: true,
      }),
    onSuccess: () => {
      setDpName("");
      setDpTags("");
      setErrorMsg(null);
      setBanner("Delay Profile created.");
      void queryClient.invalidateQueries({ queryKey: ["delayProfiles", mediaType] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create Delay Profile");
    },
  });

  const deleteDelayProfileMutation = useMutation({
    mutationFn: (profileId: string) => apiClient.deleteMediaDelayProfile(mediaType, profileId),
    onSuccess: () => {
      setErrorMsg(null);
      setBanner("Delay Profile removed.");
      void queryClient.invalidateQueries({ queryKey: ["delayProfiles", mediaType] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Failed to delete Delay Profile");
    },
  });

  const handleDelayProfileSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!dpName.trim()) {
      setErrorMsg("Delay Profile name is required.");
      return;
    }
    createDelayProfileMutation.mutate();
  };

  const queueItems = Array.isArray(queueQuery.data) ? queueQuery.data : [];
  const blocklistItems = Array.isArray(blocklistQuery.data) ? blocklistQuery.data : [];
  const delayProfiles = Array.isArray(delayProfilesQuery.data) ? delayProfilesQuery.data : [];

  return (
    <div className="card" data-testid={`download-activity-${mediaType}`}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <h2>{displayName} Download Activity</h2>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={syncMutation.isPending}
          onClick={() => syncMutation.mutate()}
        >
          {syncMutation.isPending ? "Syncing..." : "Sync Queue"}
        </button>
      </div>

      {banner ? <p role="status">{banner}</p> : null}
      {errorMsg ? <p role="alert">{errorMsg}</p> : null}

      <div style={{ marginTop: "0.75rem" }}>
        <h3>Active Queue</h3>
        <div
          style={{
            display: "flex",
            gap: "1rem",
            flexWrap: "wrap",
            marginBottom: "0.5rem",
            fontSize: "0.85rem",
          }}
        >
          <label style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
            <input
              type="checkbox"
              checked={removeBlocklist}
              onChange={(e) => setRemoveBlocklist(e.target.checked)}
            />
            <span>Blocklist on remove</span>
          </label>
          <label style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
            <input
              type="checkbox"
              checked={removeSearch}
              onChange={(e) => setRemoveSearch(e.target.checked)}
            />
            <span>Search replacement on remove</span>
          </label>
          <label style={{ display: "flex", gap: "0.35rem", alignItems: "center" }}>
            <input
              type="checkbox"
              checked={removeDeleteFiles}
              onChange={(e) => setRemoveDeleteFiles(e.target.checked)}
            />
            <span>Delete client files on remove</span>
          </label>
        </div>

        {queueItems.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>Release</th>
                <th>Client</th>
                <th>Status</th>
                <th>Progress</th>
                <th>ETA</th>
                <th>Path / Warnings</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {queueItems.map((item) => (
                <tr key={item.download_id}>
                  <td>
                    <div>{item.release_title}</div>
                    <small>{item.protocol}</small>
                  </td>
                  <td>{item.client_name || "Pending"}</td>
                  <td>
                    <span
                      className={`badge ${
                        item.status === "failed" || item.status === "import_blocked"
                          ? "badge-error"
                          : item.status === "pending_delay" || item.is_orphan
                            ? "badge-warning"
                            : "badge-ok"
                      }`}
                    >
                      {item.status}
                    </span>
                  </td>
                  <td>{item.progress_percent.toFixed(1)}%</td>
                  <td>{formatEta(item.eta_seconds)}</td>
                  <td>
                    {item.mapped_local_path ? (
                      <div>
                        <code>{item.mapped_local_path}</code>
                      </div>
                    ) : item.remote_output_path ? (
                      <div>
                        <code>{item.remote_output_path}</code>
                      </div>
                    ) : null}
                    {item.failure_reason ? <div role="alert">{item.failure_reason}</div> : null}
                    {item.warnings.map((w, idx) => (
                      <div key={idx} className="badge badge-warning">
                        {w}
                      </div>
                    ))}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      disabled={removeQueueMutation.isPending}
                      onClick={() => removeQueueMutation.mutate(item.download_id)}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>No active downloads in {displayName} queue.</p>
        )}
      </div>

      <div style={{ marginTop: "1.25rem" }}>
        <h3>Blocklist</h3>
        {blocklistItems.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>Release</th>
                <th>Protocol</th>
                <th>Reason</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {blocklistItems.map((entry) => (
                <tr key={entry.entry_id}>
                  <td>{entry.release_title}</td>
                  <td>{entry.protocol}</td>
                  <td>{entry.reason}</td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => deleteBlocklistMutation.mutate(entry.entry_id)}
                    >
                      Unblock
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>No blocklisted releases for {displayName}.</p>
        )}
      </div>

      <div style={{ marginTop: "1.25rem" }}>
        <h3>Delay Profiles</h3>
        {delayProfiles.length > 0 ? (
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Preferred</th>
                <th>Usenet Delay</th>
                <th>Torrent Delay</th>
                <th>Tags</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {delayProfiles.map((profile) => (
                <tr key={profile.profile_id}>
                  <td>
                    {profile.name}{" "}
                    {profile.tags.length === 0 && profile.order_index >= 100 ? (
                      <small>(default)</small>
                    ) : null}
                  </td>
                  <td>{profile.preferred_protocol}</td>
                  <td>{profile.usenet_delay_minutes}m</td>
                  <td>{profile.torrent_delay_minutes}m</td>
                  <td>{profile.tags.length > 0 ? profile.tags.join(", ") : "—"}</td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-secondary"
                      onClick={() => deleteDelayProfileMutation.mutate(profile.profile_id)}
                    >
                      Delete Profile
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p>No Delay Profiles loaded.</p>
        )}

        <form
          onSubmit={handleDelayProfileSubmit}
          className="form-stack"
          style={{ marginTop: "0.75rem" }}
        >
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
            <label className="form-stack">
              <span>Profile Name</span>
              <input
                className="input"
                placeholder="Prefer Usenet 4K"
                value={dpName}
                onChange={(e) => setDpName(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Preferred Protocol</span>
              <select
                className="input"
                value={dpPreferred}
                onChange={(e) => setDpPreferred(e.target.value as DownloadProtocol)}
              >
                <option value="usenet">usenet</option>
                <option value="torrent">torrent</option>
              </select>
            </label>
            <label className="form-stack">
              <span>Usenet Delay (min)</span>
              <input
                type="number"
                min={0}
                className="input"
                value={dpUsenetDelay}
                onChange={(e) => setDpUsenetDelay(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Torrent Delay (min)</span>
              <input
                type="number"
                min={0}
                className="input"
                value={dpTorrentDelay}
                onChange={(e) => setDpTorrentDelay(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Tags</span>
              <input
                className="input"
                placeholder="4k, remux"
                value={dpTags}
                onChange={(e) => setDpTags(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Priority</span>
              <input
                type="number"
                min={1}
                max={100}
                className="input"
                value={dpPriority}
                onChange={(e) => setDpPriority(e.target.value)}
              />
            </label>
          </div>
          <div>
            <button
              type="submit"
              className="btn btn-secondary"
              disabled={createDelayProfileMutation.isPending}
            >
              {createDelayProfileMutation.isPending ? "Adding..." : "Add Delay Profile"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
