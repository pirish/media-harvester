import { useCallback, useEffect, useState } from "react";
import {
  musicApi,
  type MusicBlocklistItem,
  type MusicHistoryItem,
  type MusicQueueItem,
} from "./api";

type ActivityTab = "queue" | "history" | "blocklist";

export function MusicQueueView() {
  const [subTab, setSubTab] = useState<ActivityTab>("queue");
  const [queue, setQueue] = useState<MusicQueueItem[]>([]);
  const [history, setHistory] = useState<MusicHistoryItem[]>([]);
  const [blocklist, setBlocklist] = useState<MusicBlocklistItem[]>([]);
  const [manualItem, setManualItem] = useState<MusicQueueItem | null>(null);
  const [allowPartial, setAllowPartial] = useState(false);
  const [allowQualityOverride, setAllowQualityOverride] = useState(false);
  const [manualReleaseId, setManualReleaseId] = useState("");
  const [msg, setMsg] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    const [q, h, b] = await Promise.all([
      musicApi.listQueue().catch(() => []),
      musicApi.listHistory().catch(() => []),
      musicApi.listBlocklist().catch(() => []),
    ]);
    setQueue(Array.isArray(q) ? q : []);
    setHistory(Array.isArray(h) ? h : []);
    setBlocklist(Array.isArray(b) ? b : []);
  }, []);

  useEffect(() => {
    void loadAll();
  }, [loadAll]);

  async function submitManualImport() {
    if (!manualItem) return;
    const src = manualItem.mapped_local_path || manualItem.remote_output_path || "";
    try {
      const res = await musicApi.manualImport({
        source_path: src,
        album_id: manualItem.media_item_id || undefined,
        album_release_id: manualReleaseId || undefined,
        download_id: manualItem.download_id,
        allow_partial_import: allowPartial,
        allow_quality_override: allowQualityOverride,
      });
      setMsg(
        `Manually imported ${res.imported_track_count}/${res.expected_track_count} tracks (${res.effective_quality_title})${res.is_partial ? " [Partial Album Override]" : ""}.`
      );
      setManualItem(null);
      await loadAll();
    } catch (err) {
      setMsg(err instanceof Error ? err.message : "Manual import failed");
    }
  }

  return (
    <section aria-label="Music Activity Queue History Blocklist">
      <div style={{ display: "flex", gap: "0.4rem", marginBottom: "0.75rem" }}>
        <button type="button" onClick={() => setSubTab("queue")} aria-pressed={subTab === "queue"}>
          Queue ({queue.length})
        </button>
        <button
          type="button"
          onClick={() => setSubTab("history")}
          aria-pressed={subTab === "history"}
        >
          History ({history.length})
        </button>
        <button
          type="button"
          onClick={() => setSubTab("blocklist")}
          aria-pressed={subTab === "blocklist"}
        >
          Blocklist ({blocklist.length})
        </button>
      </div>

      {msg && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{msg}</p>}

      {manualItem && (
        <div
          style={{
            border: "1px solid #10b981",
            borderRadius: "6px",
            padding: "0.75rem",
            marginBottom: "0.75rem",
          }}
        >
          <h4 style={{ marginTop: 0 }}>Manual Import: {manualItem.release_title}</h4>
          {manualItem.warning_message && (
            <p style={{ color: "#f59e0b", fontSize: "0.85rem" }}>{manualItem.warning_message}</p>
          )}
          <div style={{ display: "flex", flexDirection: "column", gap: "0.4rem" }}>
            <label>
              Target Album Release ID (optional edition switch):{" "}
              <input
                type="text"
                value={manualReleaseId}
                onChange={(e) => setManualReleaseId(e.target.value)}
                placeholder="Leave blank to auto-match best edition"
              />
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
              <input
                type="checkbox"
                checked={allowPartial}
                onChange={(e) => setAllowPartial(e.target.checked)}
              />
              Import Partial Album (audited override for Incomplete Album)
            </label>
            <label style={{ display: "flex", alignItems: "center", gap: "0.4rem" }}>
              <input
                type="checkbox"
                checked={allowQualityOverride}
                onChange={(e) => setAllowQualityOverride(e.target.checked)}
              />
              Override Quality Mismatch warning
            </label>
          </div>
          <div style={{ marginTop: "0.5rem", display: "flex", gap: "0.4rem" }}>
            <button type="button" onClick={() => void submitManualImport()}>
              Confirm Manual Import
            </button>
            <button type="button" onClick={() => setManualItem(null)}>
              Cancel
            </button>
          </div>
        </div>
      )}

      {subTab === "queue" && (
        <div style={{ display: "grid", gap: "0.5rem" }}>
          {queue.length === 0 ? (
            <p style={{ opacity: 0.75 }}>Music download queue is empty.</p>
          ) : (
            queue.map((item) => (
              <div
                key={item.download_id}
                style={{
                  padding: "0.6rem 0.75rem",
                  border: "1px solid #334155",
                  borderRadius: "6px",
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  flexWrap: "wrap",
                  gap: "0.5rem",
                }}
              >
                <div>
                  <strong>{item.release_title}</strong>
                  <div style={{ fontSize: "0.8rem", opacity: 0.85 }}>
                    {item.protocol.toUpperCase()} · {item.status} ({Math.round(item.progress * 100)}
                    %)
                  </div>
                  {item.warning_message && (
                    <div style={{ fontSize: "0.8rem", color: "#f59e0b" }}>
                      {item.warning_message}
                    </div>
                  )}
                </div>
                <div style={{ display: "flex", gap: "0.4rem" }}>
                  <button
                    type="button"
                    onClick={() => {
                      setManualItem(item);
                      setAllowPartial(false);
                      setAllowQualityOverride(false);
                      setManualReleaseId("");
                    }}
                  >
                    Manual Import
                  </button>
                  <button
                    type="button"
                    onClick={() =>
                      void musicApi.removeQueueItem(item.download_id, true).then(() => loadAll())
                    }
                  >
                    Blocklist &amp; Remove
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "history" && (
        <div style={{ display: "grid", gap: "0.4rem" }}>
          {history.length === 0 ? (
            <p style={{ opacity: 0.75 }}>No Music history events yet.</p>
          ) : (
            history.map((h) => (
              <div
                key={h.event_id}
                style={{
                  padding: "0.5rem 0.75rem",
                  border: "1px solid #334155",
                  borderRadius: "6px",
                  fontSize: "0.85rem",
                }}
              >
                <strong>[{h.event_type}]</strong> {h.release_title}{" "}
                {h.quality_id ? `(${h.quality_id})` : ""} · {h.created_at}
              </div>
            ))
          )}
        </div>
      )}

      {subTab === "blocklist" && (
        <div style={{ display: "grid", gap: "0.4rem" }}>
          {blocklist.length === 0 ? (
            <p style={{ opacity: 0.75 }}>Music blocklist is empty.</p>
          ) : (
            blocklist.map((b) => (
              <div
                key={b.entry_id}
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  padding: "0.5rem 0.75rem",
                  border: "1px solid #334155",
                  borderRadius: "6px",
                }}
              >
                <div>
                  <strong>{b.release_title}</strong>
                  <div style={{ fontSize: "0.8rem", opacity: 0.8 }}>{b.reason}</div>
                </div>
                <button
                  type="button"
                  onClick={() =>
                    void musicApi.deleteBlocklistEntry(b.entry_id).then(() => loadAll())
                  }
                >
                  Remove
                </button>
              </div>
            ))
          )}
        </div>
      )}
    </section>
  );
}
