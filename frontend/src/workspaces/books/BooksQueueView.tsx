import { useEffect, useState } from "react";
import { booksApi, type QueueItem } from "./api";

export function BooksQueueView() {
  const [subTab, setSubTab] = useState<"queue" | "history" | "blocklist">("queue");
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [history, setHistory] = useState<Array<Record<string, unknown>>>([]);
  const [blocklist, setBlocklist] = useState<Array<Record<string, unknown>>>([]);
  const [overrideTarget, setOverrideTarget] = useState<QueueItem | null>(null);
  const [overrideBookId, setOverrideBookId] = useState("");
  const [overrideReason, setOverrideReason] = useState("");
  const [overrideValidation, setOverrideValidation] = useState(true);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  const load = async () => {
    const [q, h, b] = await Promise.all([
      booksApi.listQueue().catch(() => []),
      booksApi.listHistory().catch(() => []),
      booksApi.listBlocklist().catch(() => []),
    ]);
    setQueue(q);
    setHistory(h);
    setBlocklist(b);
  };

  useEffect(() => {
    void load();
  }, []);

  const submitManualImport = async () => {
    if (!overrideTarget || !overrideBookId.trim()) return;
    const res = await booksApi.manualImport({
      source_path: overrideTarget.mapped_local_path || overrideTarget.remote_output_path || "",
      book_id: overrideBookId.trim(),
      tracked_download_id: overrideTarget.download_id,
      protocol: overrideTarget.protocol,
      override_validation: overrideValidation,
      override_reason: overrideReason.trim() || "Manual Import override confirmed",
    });
    setStatusMsg(res.message);
    setOverrideTarget(null);
    await load();
  };

  return (
    <section aria-label="Books Queue, History and Blocklist">
      <div style={{ display: "flex", gap: "0.4rem", marginBottom: "0.75rem" }}>
        <button type="button" onClick={() => setSubTab("queue")} aria-pressed={subTab === "queue"}>
          Queue ({queue.length})
        </button>
        <button type="button" onClick={() => setSubTab("history")} aria-pressed={subTab === "history"}>
          History ({history.length})
        </button>
        <button type="button" onClick={() => setSubTab("blocklist")} aria-pressed={subTab === "blocklist"}>
          Blocklist ({blocklist.length})
        </button>
      </div>

      {statusMsg && <p style={{ color: "#10b981", fontSize: "0.85rem" }}>{statusMsg}</p>}

      {subTab === "queue" && (
        <ul style={{ listStyle: "none", padding: 0, display: "grid", gap: "0.45rem" }}>
          {queue.length === 0 && <li style={{ opacity: 0.75 }}>Books download queue is empty.</li>}
          {queue.map((item) => (
            <li
              key={item.download_id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "0.55rem",
                border: "1px solid #334155",
                borderRadius: "6px",
              }}
            >
              <div>
                <strong>{item.release_title}</strong> ({item.protocol}) — {item.status}
                {item.warnings.length > 0 && (
                  <div style={{ color: "#f59e0b", fontSize: "0.8rem" }}>
                    {item.warnings.join("; ")}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  setOverrideTarget(item);
                  setOverrideBookId(item.media_item_id || "");
                }}
              >
                Manual Import
              </button>
            </li>
          ))}
        </ul>
      )}

      {overrideTarget && (
        <div style={{ marginTop: "0.75rem", padding: "0.75rem", border: "1px solid #ea580c", borderRadius: "8px" }}>
          <h4>Manual Import: {overrideTarget.release_title}</h4>
          <div style={{ display: "grid", gap: "0.5rem" }}>
            <input
              type="text"
              value={overrideBookId}
              onChange={(e) => setOverrideBookId(e.target.value)}
              placeholder="Target Book ID"
            />
            <label style={{ fontSize: "0.85rem" }}>
              <input
                type="checkbox"
                checked={overrideValidation}
                onChange={(e) => setOverrideValidation(e.target.checked)}
              />{" "}
              Confirm Audited Validation Override (Metadata/Language/Omnibus)
            </label>
            <input
              type="text"
              value={overrideReason}
              onChange={(e) => setOverrideReason(e.target.value)}
              placeholder="Override reason (logged in History)"
            />
            <div style={{ display: "flex", gap: "0.5rem" }}>
              <button type="button" onClick={() => void submitManualImport()}>
                Confirm Manual Import
              </button>
              <button type="button" onClick={() => setOverrideTarget(null)}>
                Cancel
              </button>
            </div>
          </div>
        </div>
      )}

      {subTab === "history" && (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {history.length === 0 && <li style={{ opacity: 0.75 }}>No Books history events yet.</li>}
          {history.map((h, i) => (
            <li key={i} style={{ padding: "0.4rem 0", borderBottom: "1px solid #1e293b", fontSize: "0.85rem" }}>
              <strong>{String(h.event_type || "")}</strong> — {String(h.release_title || "")}
            </li>
          ))}
        </ul>
      )}

      {subTab === "blocklist" && (
        <ul style={{ listStyle: "none", padding: 0 }}>
          {blocklist.length === 0 && <li style={{ opacity: 0.75 }}>Books blocklist is empty.</li>}
          {blocklist.map((b, i) => (
            <li key={i} style={{ padding: "0.4rem 0", borderBottom: "1px solid #1e293b", fontSize: "0.85rem" }}>
              {String(b.release_title || "")} ({String(b.reason || "")})
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
