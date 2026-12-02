import { useState } from "react";
import type { QualityProfile } from "../../api/client";
import {
  musicApi,
  type ArtistMonitorPolicy,
  type MusicMetadataProfile,
  type MusicRootFolder,
  type MusicSearchResult,
} from "./api";

interface Props {
  qualityProfiles: QualityProfile[];
  metadataProfiles: MusicMetadataProfile[];
  rootFolders: MusicRootFolder[];
  onAdded: (artistId: string) => void;
}

const POLICIES: Array<{ value: ArtistMonitorPolicy; label: string }> = [
  { value: "all", label: "All Albums" },
  { value: "future", label: "Future Albums" },
  { value: "missing", label: "Missing Albums" },
  { value: "existing", label: "Existing Albums" },
  { value: "first", label: "First Album" },
  { value: "latest", label: "Latest Album" },
  { value: "none", label: "None" },
];

export function AddArtistView({
  qualityProfiles,
  metadataProfiles,
  rootFolders,
  onAdded,
}: Props) {
  const [query, setQuery] = useState("");
  const [entity, setEntity] = useState<"artist" | "album">("artist");
  const [results, setResults] = useState<MusicSearchResult[]>([]);
  const [loading, setLoading] = useState(false);
  const [addingId, setAddingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [qualityProfileId, setQualityProfileId] = useState(
    qualityProfiles.find((p) => p.is_default)?.profile_id || qualityProfiles[0]?.profile_id || ""
  );
  const [metadataProfileId, setMetadataProfileId] = useState(
    metadataProfiles.find((p) => p.is_default)?.id || metadataProfiles[0]?.id || ""
  );
  const [rootFolderId, setRootFolderId] = useState(
    rootFolders.find((r) => r.is_default)?.id || rootFolders[0]?.id || ""
  );
  const [monitorPolicy, setMonitorPolicy] = useState<ArtistMonitorPolicy>("all");
  const [searchOnAdd, setSearchOnAdd] = useState(false);

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      const items = await musicApi.searchMetadata(query.trim(), entity);
      setResults(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "MusicBrainz search failed");
    } finally {
      setLoading(false);
    }
  }

  async function handleAdd(item: MusicSearchResult) {
    const artistMbid = item.entity === "artist" ? item.musicbrainz_id : item.artist_mbid;
    if (!artistMbid) {
      setError("Cannot determine MusicBrainz Artist ID for this album.");
      return;
    }
    setAddingId(item.musicbrainz_id);
    setError(null);
    try {
      const created = await musicApi.addArtist({
        musicbrainz_artist_id: artistMbid,
        quality_profile_id: qualityProfileId || undefined,
        metadata_profile_id: metadataProfileId || undefined,
        root_folder_id: rootFolderId || undefined,
        monitored: true,
        monitor_policy: monitorPolicy,
        search_for_missing: searchOnAdd,
        target_release_group_mbid: item.entity === "album" ? item.musicbrainz_id : undefined,
      });
      onAdded(created.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed adding artist");
    } finally {
      setAddingId(null);
    }
  }

  return (
    <section aria-label="Add Artist or Album">
      <h3 style={{ marginTop: 0 }}>Add Artist / Album (Zero-Key MusicBrainz)</h3>
      <form
        onSubmit={handleSearch}
        style={{ display: "flex", gap: "0.5rem", flexWrap: "wrap", marginBottom: "1rem" }}
      >
        <select
          aria-label="Search Entity"
          value={entity}
          onChange={(e) => setEntity(e.target.value as "artist" | "album")}
        >
          <option value="artist">Artist</option>
          <option value="album">Album (Release Group)</option>
        </select>
        <input
          type="text"
          aria-label="MusicBrainz Search Query"
          placeholder="Search artist, album, or MusicBrainz MBID..."
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          style={{ flex: "1 1 260px", padding: "0.4rem 0.6rem" }}
        />
        <button type="submit" disabled={loading}>
          {loading ? "Searching..." : "Search MusicBrainz"}
        </button>
      </form>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
          gap: "0.5rem",
          marginBottom: "1rem",
          padding: "0.75rem",
          border: "1px solid #334155",
          borderRadius: "6px",
        }}
      >
        <label>
          Root Folder
          <select
            aria-label="Music Root Folder"
            value={rootFolderId}
            onChange={(e) => setRootFolderId(e.target.value)}
            style={{ width: "100%" }}
          >
            {rootFolders.map((rf) => (
              <option key={rf.id} value={rf.id}>
                {rf.label || rf.path}
              </option>
            ))}
          </select>
        </label>
        <label>
          Metadata Profile
          <select
            aria-label="Music Metadata Profile"
            value={metadataProfileId}
            onChange={(e) => setMetadataProfileId(e.target.value)}
            style={{ width: "100%" }}
          >
            {metadataProfiles.map((mp) => (
              <option key={mp.id} value={mp.id}>
                {mp.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Quality Profile
          <select
            aria-label="Music Quality Profile"
            value={qualityProfileId}
            onChange={(e) => setQualityProfileId(e.target.value)}
            style={{ width: "100%" }}
          >
            {qualityProfiles.map((qp) => (
              <option key={qp.profile_id} value={qp.profile_id}>
                {qp.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Monitor Policy
          <select
            aria-label="Artist Monitor Policy"
            value={monitorPolicy}
            onChange={(e) => setMonitorPolicy(e.target.value as ArtistMonitorPolicy)}
            style={{ width: "100%" }}
          >
            {POLICIES.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </label>
        <label style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
          <input
            type="checkbox"
            checked={searchOnAdd}
            onChange={(e) => setSearchOnAdd(e.target.checked)}
          />
          Search missing on add
        </label>
      </div>

      {error && (
        <p role="alert" style={{ color: "#f87171" }}>
          {error}
        </p>
      )}

      <div style={{ display: "grid", gap: "0.75rem" }}>
        {results.map((item) => (
          <div
            key={`${item.entity}-${item.musicbrainz_id}`}
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              gap: "0.75rem",
              padding: "0.75rem",
              border: "1px solid #334155",
              borderRadius: "6px",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: "0.75rem" }}>
              {item.artwork_url && (
                <img
                  src={item.artwork_url}
                  alt={item.title}
                  width={56}
                  height={56}
                  style={{ borderRadius: "4px", objectFit: "cover" }}
                />
              )}
              <div>
                <strong>{item.title}</strong>{" "}
                {item.release_year ? <span>({item.release_year})</span> : null}
                {item.primary_type ? (
                  <span style={{ marginLeft: "0.5rem", fontSize: "0.8rem", color: "#10b981" }}>
                    [{item.primary_type}]
                  </span>
                ) : null}
                {item.disambiguation ? (
                  <div style={{ fontSize: "0.85rem", opacity: 0.8 }}>{item.disambiguation}</div>
                ) : null}
                {item.entity === "album" && item.artist_name ? (
                  <div style={{ fontSize: "0.85rem", opacity: 0.85 }}>Artist: {item.artist_name}</div>
                ) : null}
                {item.genres.length > 0 && (
                  <div style={{ fontSize: "0.75rem", opacity: 0.7 }}>{item.genres.join(", ")}</div>
                )}
              </div>
            </div>
            <div>
              {item.already_in_library ? (
                <span style={{ color: "#10b981", fontWeight: 600 }}>In Library</span>
              ) : (
                <button
                  type="button"
                  disabled={addingId === item.musicbrainz_id}
                  onClick={() => void handleAdd(item)}
                >
                  {addingId === item.musicbrainz_id
                    ? "Adding..."
                    : item.entity === "album"
                      ? "Add Album"
                      : "Add Artist"}
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
