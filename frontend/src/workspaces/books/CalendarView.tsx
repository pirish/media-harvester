import { useEffect, useState } from "react";
import { booksApi, type BooksCalendarEntry } from "./api";

export function CalendarView() {
  const [entries, setEntries] = useState<BooksCalendarEntry[]>([]);
  const [viewMode, setViewMode] = useState<"month" | "week" | "agenda">("agenda");
  const [monitoredOnly, setMonitoredOnly] = useState(true);

  useEffect(() => {
    void booksApi
      .listCalendar({ monitored_only: monitoredOnly })
      .then(setEntries)
      .catch(() => setEntries([]));
  }, [monitoredOnly]);

  return (
    <section aria-label="Books Calendar">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
        <div style={{ display: "flex", gap: "0.4rem" }}>
          <button type="button" onClick={() => setViewMode("month")} aria-pressed={viewMode === "month"}>
            Month
          </button>
          <button type="button" onClick={() => setViewMode("week")} aria-pressed={viewMode === "week"}>
            Week
          </button>
          <button type="button" onClick={() => setViewMode("agenda")} aria-pressed={viewMode === "agenda"}>
            Agenda
          </button>
        </div>
        <div style={{ display: "flex", gap: "0.75rem", alignItems: "center", fontSize: "0.85rem" }}>
          <label>
            <input
              type="checkbox"
              checked={monitoredOnly}
              onChange={(e) => setMonitoredOnly(e.target.checked)}
            />{" "}
            Monitored Only
          </label>
          <a href="/api/v1/books/calendar.ics" target="_blank" rel="noreferrer">
            Subscribe (.ics)
          </a>
        </div>
      </div>

      {entries.length === 0 ? (
        <p style={{ opacity: 0.75 }}>No upcoming or dated book publications in view ({viewMode}).</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0, display: "grid", gap: "0.45rem" }}>
          {entries.map((e) => (
            <li
              key={e.book_id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                padding: "0.55rem",
                border: "1px solid #334155",
                borderRadius: "6px",
              }}
            >
              <div>
                <strong>{e.release_date}</strong> · {e.title} ({e.author_name})
                {e.series_title ? ` — ${e.series_title} #${e.series_position || "?"}` : ""}
              </div>
              <span style={{ fontSize: "0.8rem" }}>{e.status}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
