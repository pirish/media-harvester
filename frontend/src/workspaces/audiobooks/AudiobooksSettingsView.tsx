import { useEffect, useState } from "react";
import { apiClient, type QualityDefinition, type QualityProfile } from "../../api/client";
import { NotificationsPanel } from "../../components/NotificationsPanel";
import {
  audiobooksApi,
  formatBytes,
  type AudiobooksNamingPreview,
  type AudiobooksPreferences,
  type AudiobooksRootFolder,
} from "./api";

interface Props {
  isAdmin: boolean;
  rootFolders: AudiobooksRootFolder[];
  profiles: QualityProfile[];
  onChanged: () => Promise<void>;
}

export function AudiobooksSettingsView({ isAdmin, rootFolders, profiles, onChanged }: Props) {
  const [prefs, setPrefs] = useState<AudiobooksPreferences | null>(null);
  const [qdefs, setQdefs] = useState<QualityDefinition[]>([]);
  const [newPath, setNewPath] = useState("");
  const [newLabel, setNewLabel] = useState("");
  const [preview, setPreview] = useState<AudiobooksNamingPreview | null>(null);
  const [partCount, setPartCount] = useState(12);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    void audiobooksApi
      .getPreferences()
      .then((p) => setPrefs(p))
      .catch(() => setPrefs(null));
    void apiClient
      .fetchQualityDefinitions("audiobooks")
      .then((d) => setQdefs(Array.isArray(d) ? d : []))
      .catch(() => setQdefs([]));
  }, []);

  const savePrefs = async () => {
    if (!prefs) return;
    const saved = await audiobooksApi.updatePreferences(prefs);
    setPrefs(saved);
    setMsg("Audiobooks preferences saved.");
  };

  const runPreview = async () => {
    if (!prefs) return;
    const res = await audiobooksApi.previewNaming({
      multi_file_format: prefs.multi_file_format,
      author_folder_format: prefs.author_folder_format,
      part_count: partCount,
    });
    setPreview(res);
  };

  return (
    <section aria-label="Audiobooks Settings">
      <h3>Isolated Audiobooks Settings</h3>
      {msg && <p role="status">{msg}</p>}

      <h4>Audiobooks Root Folders ({rootFolders.length})</h4>
      <ul>
        {rootFolders.map((rf) => (
          <li key={rf.id}>
            <code>{rf.path}</code> ({rf.label || "Default"}) —{" "}
            {rf.accessible ? `Free: ${formatBytes(rf.free_space_bytes)}` : "Inaccessible"}{" "}
            {isAdmin && (
              <button
                type="button"
                onClick={async () => {
                  await audiobooksApi.deleteRootFolder(rf.id);
                  await onChanged();
                }}
              >
                Remove
              </button>
            )}
          </li>
        ))}
      </ul>
      {isAdmin && (
        <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem" }}>
          <input
            type="text"
            value={newPath}
            onChange={(e) => setNewPath(e.target.value)}
            placeholder="/media/audiobooks"
          />
          <input
            type="text"
            value={newLabel}
            onChange={(e) => setNewLabel(e.target.value)}
            placeholder="Label"
          />
          <button
            type="button"
            onClick={async () => {
              if (!newPath.trim()) return;
              await audiobooksApi.createRootFolder({ path: newPath.trim(), label: newLabel.trim() });
              setNewPath("");
              setNewLabel("");
              await onChanged();
            }}
          >
            Add Root Folder
          </button>
        </div>
      )}

      {prefs && (
        <div style={{ marginBottom: "1rem" }}>
          <h4>Duration Validation & Multi-File Naming</h4>
          <div style={{ display: "grid", gap: "0.5rem", maxWidth: 560 }}>
            <label>
              Duration Tolerance (%):{" "}
              <input
                type="number"
                min={0}
                max={100}
                value={prefs.duration_tolerance_percent}
                disabled={!isAdmin}
                onChange={(e) =>
                  setPrefs({ ...prefs, duration_tolerance_percent: Number(e.target.value) })
                }
              />
            </label>
            <label>
              Multi-File Part Format:{" "}
              <input
                type="text"
                value={prefs.multi_file_format}
                disabled={!isAdmin}
                onChange={(e) => setPrefs({ ...prefs, multi_file_format: e.target.value })}
                style={{ width: "100%" }}
              />
            </label>
            <label>
              Preview Part Count:{" "}
              <input
                type="number"
                min={1}
                max={500}
                value={partCount}
                onChange={(e) => setPartCount(Number(e.target.value))}
              />
            </label>
            <div style={{ display: "flex", gap: "0.5rem" }}>
              {isAdmin && (
                <button type="button" onClick={() => void savePrefs()}>
                  Save Preferences
                </button>
              )}
              <button type="button" onClick={() => void runPreview()}>
                Preview Naming
              </button>
            </div>
          </div>
          {preview && (
            <div style={{ marginTop: "0.5rem", fontSize: "0.85rem" }}>
              <div>Single M4B: <code>{preview.single_file_path}</code></div>
              <div>Multi-File Sample: <code>{preview.multi_file_sample_paths.join(" , ")}</code></div>
            </div>
          )}
        </div>
      )}

      <h4>Quality Profiles ({profiles.length})</h4>
      <ul>
        {profiles.map((p) => (
          <li key={p.profile_id}>
            <strong>{p.name}</strong> {p.is_default ? "(Default)" : ""} — Cutoff: {p.cutoff_quality_id}
          </li>
        ))}
      </ul>

      <h4>Audiobooks Quality Definitions (MB / Hour)</h4>
      <table style={{ width: "100%", borderCollapse: "collapse" }}>
        <thead>
          <tr>
            <th align="left">Tier</th>
            <th align="left">Sizing Mode</th>
            <th align="left">Min</th>
            <th align="left">Preferred</th>
            <th align="left">Max</th>
          </tr>
        </thead>
        <tbody>
          {qdefs.map((d) => (
            <tr key={d.quality_id}>
              <td>{d.title}</td>
              <td>{d.sizing_mode}</td>
              <td>{d.min_size}</td>
              <td>{d.preferred_size}</td>
              <td>{d.max_size}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <div style={{ marginTop: "1.25rem" }}>
        <NotificationsPanel mediaType="audiobooks" isAdmin={isAdmin} canMutate={isAdmin} />
      </div>
    </section>
  );
}
