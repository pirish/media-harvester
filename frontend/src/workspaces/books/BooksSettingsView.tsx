import { useEffect, useState } from "react";
import { NotificationsPanel } from "../../components/NotificationsPanel";
import {
  booksApi,
  type BookMetadataProfile,
  type BookRootFolder,
  type BooksNamingConfig,
  type BooksNamingPreview,
  type MultiFormatPolicy,
  type PluginInstanceItem,
} from "./api";

interface Props {
  isAdmin: boolean;
  rootFolders: BookRootFolder[];
  metadataProfiles: BookMetadataProfile[];
  onChanged: () => void;
}

export function BooksSettingsView({ isAdmin, rootFolders, metadataProfiles, onChanged }: Props) {
  const [newRootPath, setNewRootPath] = useState("");
  const [newRootLabel, setNewRootLabel] = useState("");
  const [naming, setNaming] = useState<BooksNamingConfig | null>(null);
  const [preview, setPreview] = useState<BooksNamingPreview | null>(null);
  const [newProfileName, setNewProfileName] = useState("");
  const [newProfileLangs, setNewProfileLangs] = useState("en");
  const [providers, setProviders] = useState<PluginInstanceItem[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  useEffect(() => {
    void booksApi.getNamingConfig().then(setNaming).catch(() => setNaming(null));
    void booksApi
      .listMetadataProviderInstances()
      .then((list) =>
        setProviders(list.filter((p) => p.plugin_id.startsWith("books."))),
      )
      .catch(() => setProviders([]));
  }, []);

  const handleAddRoot = async () => {
    if (!newRootPath.trim()) return;
    await booksApi.createRootFolder({
      path: newRootPath.trim(),
      label: newRootLabel.trim(),
      is_default: rootFolders.length === 0,
    });
    setNewRootPath("");
    setNewRootLabel("");
    setStatusMsg("Books root folder added.");
    onChanged();
  };

  const handleSaveNaming = async () => {
    if (!naming) return;
    const saved = await booksApi.updateNamingConfig(naming);
    setNaming(saved);
    const pv = await booksApi.previewNaming({
      flat_folder_mode: saved.flat_folder_mode,
      author_folder_format: saved.author_folder_format,
      book_folder_format: saved.book_folder_format,
      book_file_format: saved.book_file_format,
      illegal_char_replacement: saved.illegal_char_replacement,
    });
    setPreview(pv);
    setStatusMsg("Books naming & multi-format import policy saved.");
  };

  const handleCreateProfile = async () => {
    if (!newProfileName.trim()) return;
    await booksApi.createMetadataProfile({
      name: newProfileName.trim(),
      is_default: false,
      allowed_languages: newProfileLangs
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      min_pages: 30,
      skip_missing_isbn: false,
      skip_summaries: true,
      skip_box_sets: false,
    });
    setNewProfileName("");
    setStatusMsg("Book Metadata Profile created.");
    onChanged();
  };

  const toggleProvider = async (inst: PluginInstanceItem) => {
    const updated = await booksApi.updatePluginInstance(inst.instance_id, {
      enabled: !inst.enabled,
    });
    setProviders((prev) => prev.map((p) => (p.instance_id === inst.instance_id ? updated : p)));
    setStatusMsg(`Updated provider '${inst.display_name}'.`);
  };

  return (
    <section aria-label="Books Settings" style={{ display: "grid", gap: "1.25rem" }}>
      {statusMsg && <p style={{ color: "#10b981", margin: 0 }}>{statusMsg}</p>}

      <div>
        <h4>Books Root Folders</h4>
        <ul>
          {rootFolders.map((rf) => (
            <li key={rf.id}>
              <strong>{rf.label}</strong>: {rf.path} {rf.is_default ? "(Default)" : ""}
              {isAdmin && (
                <button
                  type="button"
                  style={{ marginLeft: "0.5rem" }}
                  onClick={async () => {
                    await booksApi.deleteRootFolder(rf.id);
                    onChanged();
                  }}
                >
                  Delete
                </button>
              )}
            </li>
          ))}
        </ul>
        {isAdmin && (
          <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
            <input
              type="text"
              value={newRootPath}
              onChange={(e) => setNewRootPath(e.target.value)}
              placeholder="/books"
            />
            <input
              type="text"
              value={newRootLabel}
              onChange={(e) => setNewRootLabel(e.target.value)}
              placeholder="Label (optional)"
            />
            <button type="button" onClick={() => void handleAddRoot()}>
              Add Root Folder
            </button>
          </div>
        )}
      </div>

      <div>
        <h4>Book Metadata Profiles</h4>
        <ul>
          {metadataProfiles.map((mp) => (
            <li key={mp.id}>
              <strong>{mp.name}</strong> {mp.is_default ? "(Default)" : ""} — Languages:{" "}
              {mp.allowed_languages.length ? mp.allowed_languages.join(", ") : "Any"} · Min Pages:{" "}
              {mp.min_pages} · Skip Summaries: {mp.skip_summaries ? "Yes" : "No"}
            </li>
          ))}
        </ul>
        <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
          <input
            type="text"
            value={newProfileName}
            onChange={(e) => setNewProfileName(e.target.value)}
            placeholder="Profile Name"
          />
          <input
            type="text"
            value={newProfileLangs}
            onChange={(e) => setNewProfileLangs(e.target.value)}
            placeholder="Languages (e.g. en,fr)"
          />
          <button type="button" onClick={() => void handleCreateProfile()}>
            Create Profile
          </button>
        </div>
      </div>

      {naming && (
        <div>
          <h4>Books Naming Templates &amp; Multi-Format Bundle Policy</h4>
          <div style={{ display: "grid", gap: "0.5rem", maxWidth: "640px" }}>
            <label>
              Author Folder:{" "}
              <input
                type="text"
                value={naming.author_folder_format}
                onChange={(e) => setNaming({ ...naming, author_folder_format: e.target.value })}
                style={{ width: "100%" }}
              />
            </label>
            <label>
              Book Folder:{" "}
              <input
                type="text"
                value={naming.book_folder_format}
                onChange={(e) => setNaming({ ...naming, book_folder_format: e.target.value })}
                style={{ width: "100%" }}
              />
            </label>
            <label>
              Book Filename:{" "}
              <input
                type="text"
                value={naming.book_file_format}
                onChange={(e) => setNaming({ ...naming, book_file_format: e.target.value })}
                style={{ width: "100%" }}
              />
            </label>
            <label>
              <input
                type="checkbox"
                disabled={!isAdmin}
                checked={naming.flat_folder_mode}
                onChange={(e) => setNaming({ ...naming, flat_folder_mode: e.target.checked })}
              />{" "}
              Flat Drop-In Folder Mode (Calibre Auto-Add / Kavita / Komga)
            </label>
            <label>
              Multi-Format Bundle Policy:{" "}
              <select
                disabled={!isAdmin}
                value={naming.multi_format_policy}
                onChange={(e) =>
                  setNaming({ ...naming, multi_format_policy: e.target.value as MultiFormatPolicy })
                }
              >
                <option value="import_best_format_only">Import Best Format Only (Default)</option>
                <option value="import_all_allowed_formats">Import All Allowed Formats</option>
              </select>
            </label>
            <div style={{ display: "flex", gap: "0.5rem" }}>
              <button type="button" onClick={() => void handleSaveNaming()}>
                Save &amp; Preview Naming
              </button>
              <button
                type="button"
                onClick={async () => {
                  const res = await booksApi.runDiskSync();
                  setStatusMsg(
                    `Disk Sync checked ${res.checked_files} file(s), removed ${res.removed_orphans} orphan(s).`,
                  );
                }}
              >
                Run Books Disk Sync
              </button>
            </div>
          </div>
          {preview && (
            <div style={{ marginTop: "0.6rem", fontSize: "0.8rem", opacity: 0.9 }}>
              <div>Standalone: {preview.standalone_book_path}</div>
              <div>Series: {preview.series_book_path}</div>
              <div>Flat Drop-In: {preview.flat_dropin_path}</div>
            </div>
          )}
        </div>
      )}

      <div>
        <h4>Book Metadata Providers (Priority Order with Automatic Fallback)</h4>
        <ul>
          {providers.map((p) => (
            <li key={p.instance_id}>
              <strong>{p.display_name}</strong> ({p.plugin_id}) —{" "}
              {p.enabled ? "Enabled" : "Disabled"}
              {isAdmin && (
                <button
                  type="button"
                  style={{ marginLeft: "0.5rem" }}
                  onClick={() => void toggleProvider(p)}
                >
                  {p.enabled ? "Disable" : "Enable"}
                </button>
              )}
            </li>
          ))}
        </ul>
      </div>

      <NotificationsPanel mediaType="books" isAdmin={isAdmin} canMutate={isAdmin} />
    </section>
  );
}
