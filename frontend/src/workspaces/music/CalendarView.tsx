import { useCallback, useEffect, useState } from "react";
import { musicApi, type MusicCalendarEvent } from "./api";

export function CalendarView() {
  const [events, setEvents] = useState<MusicCalendarEvent[]>([]);
  const [monitoredOnly, setMonitoredOnly] = useState(true);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const items = await musicApi.getCalendar({ monitored_only: monitoredOnly });
      setEvents(items);
    } catch {
      setEvents([]);
    } finally {
      setLoading(false);
    }
  }, [monitoredOnly]);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <section aria-label="Music Release Calendar">
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "0.5rem",
          marginBottom: "0.75rem",
        }}
      >
        <h3 style={{ margin: 0 }}>Music Release Calendar</h3>
        <div style={{ display: "flex", gap: "0.75rem", alignItems: "center" }}>
          <label style={{ display: "flex", alignItems: "center", gap: "0.3rem" }}>
            <input
              type="checkbox"
              checked={monitoredOnly}
              onChange={(e) => setMonitoredOnly(e.target.checked)}
            />
            Monitored only
          </label>
          <a href="/api/v1/music/calendar.ics" target="_blank" rel="noreferrer">
            Subscribe iCalendar (.ics)
          </a>
        </div>
      </div>

      {loading ? (
        <p>Loading release calendar...</p>
      ) : events.length === 0 ? (
        <p style={{ opacity: 0.75 }}>No upcoming or recent album releases in this window.</p>
      ) : (
        <div style={{ display: "grid", gap: "0.5rem" }}>
          {events.map((ev) => (
            <div
              key={ev.album_id}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                padding: "0.6rem 0.75rem",
                border: "1px solid #334155",
                borderRadius: "6px",
              }}
            >
              <div>
                <strong>
                  {ev.artist_name} — {ev.album_title}
                </strong>
                <div style={{ fontSize: "0.8rem", opacity: 0.8 }}>
                  {ev.release_date} · {ev.primary_type}
                  {ev.secondary_types.length > 0 ? ` (${ev.secondary_types.join(", ")})` : ""}
                </div>
              </div>
              <span
                style={{
                  fontSize: "0.8rem",
                  fontWeight: 600,
                  color: ev.status === "owned" ? "#10b981" : "#f59e0b",
                }}
              >
                {ev.status.toUpperCase()}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
