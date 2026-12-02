import { useEffect, useState } from "react";
import { apiClient, type MovieCollection } from "../../api/client";

interface CollectionsViewProps {
  onUpdated: () => Promise<void>;
}

export function CollectionsView({ onUpdated }: CollectionsViewProps) {
  const [collections, setCollections] = useState<MovieCollection[]>([]);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const load = async () => {
    setCollections(await apiClient.fetchMovieCollections());
  };

  useEffect(() => {
    void load();
  }, []);

  const toggleMonitor = async (col: MovieCollection) => {
    setBusyId(col.collection_id);
    try {
      await apiClient.updateMovieCollection(col.collection_id, { monitored: !col.monitored });
      await load();
    } finally {
      setBusyId(null);
    }
  };

  const addMissing = async (col: MovieCollection) => {
    setBusyId(col.collection_id);
    setStatusMsg(null);
    try {
      const res = await apiClient.addMissingCollectionMovies(col.collection_id);
      setStatusMsg(
        `Added ${res.added_count} missing movie(s) from ${col.title} (${res.skipped_excluded_count} excluded).`,
      );
      await load();
      await onUpdated();
    } catch (err) {
      setStatusMsg(err instanceof Error ? err.message : "Failed to add missing movies");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <section aria-label="Movie Collections">
      <h3>Movie Collections</h3>
      {statusMsg && <p role="status">{statusMsg}</p>}
      {collections.length === 0 ? (
        <p>No TMDB collections discovered yet. Add movies belonging to a franchise to populate Collections.</p>
      ) : (
        <div style={{ display: "grid", gap: "0.75rem" }}>
          {collections.map((col) => (
            <article key={col.collection_id} style={{ border: "1px solid #334155", borderRadius: "8px", padding: "0.75rem" }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: "0.5rem" }}>
                <div>
                  <strong>{col.title}</strong>{" "}
                  <small>({col.owned_count} owned / {col.missing_count} missing)</small>
                </div>
                <div style={{ display: "flex", gap: "0.5rem" }}>
                  <button
                    type="button"
                    disabled={busyId === col.collection_id}
                    onClick={() => void toggleMonitor(col)}
                  >
                    {col.monitored ? "Monitoring On" : "Monitoring Off"}
                  </button>
                  {col.missing_count > 0 && (
                    <button
                      type="button"
                      disabled={busyId === col.collection_id}
                      onClick={() => void addMissing(col)}
                    >
                      Add Missing Movies
                    </button>
                  )}
                </div>
              </div>
              <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.25rem", fontSize: "0.85rem" }}>
                {col.parts.map((p) => (
                  <li key={p.tmdb_id}>
                    {p.title} {p.year ? `(${p.year})` : ""} —{" "}
                    {p.in_library ? `In Library (${p.status ?? "tracked"})` : p.excluded ? "Excluded" : "Missing"}
                  </li>
                ))}
              </ul>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
