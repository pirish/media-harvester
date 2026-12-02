import { useCallback, useEffect, useState } from "react";
import { tvApi, type TvCalendarEvent } from "./api";

const STATUS_COLOR: Record<string, string> = {
  downloaded: "#22c55e",
  downloading: "#06b6d4",
  missing: "#ef4444",
  unaired: "#94a3b8",
};

export function CalendarView() {
  const [events, setEvents] = useState<TvCalendarEvent[]>([]);
  const [mode, setMode] = useState<"agenda" | "week" | "month">("agenda");
  const [includeUnmonitored, setIncludeUnmonitored] = useState(false);
  const [premieresOnly, setPremieresOnly] = useState(false);
  const [finalesOnly, setFinalesOnly] = useState(false);
  const [copied, setCopied] = useState(false);

  const load = useCallback(async () => {
    const p = new URLSearchParams();
    if (includeUnmonitored) p.set("include_unmonitored", "true");
    if (premieresOnly) p.set("premieres_only", "true");
    if (finalesOnly) p.set("finales_only", "true");
    const data = await tvApi.listCalendar(p).catch(() => []);
    setEvents(Array.isArray(data) ? data : []);
  }, [includeUnmonitored, premieresOnly, finalesOnly]);

  useEffect(() => {
    void load();
  }, [load]);

  const icsUrl = `${window.location.origin}/api/v1/tv/calendar.ics`;

  return (
    <section aria-label="TV Air-Date Calendar">
      <div
        style={{
          display: "flex",
          gap: "0.75rem",
          flexWrap: "wrap",
          alignItems: "center",
          marginBottom: "0.75rem",
        }}
      >
        {(["agenda", "week", "month"] as const).map((m) => (
          <button
            key={m}
            type="button"
            onClick={() => setMode(m)}
            style={{ border: mode === m ? "1px solid #06b6d4" : "1px solid #334155" }}
          >
            {m[0].toUpperCase() + m.slice(1)}
          </button>
        ))}
        <label style={{ display: "inline-flex", gap: "0.25rem", alignItems: "center" }}>
          <input
            type="checkbox"
            checked={includeUnmonitored}
            onChange={(e) => setIncludeUnmonitored(e.target.checked)}
          />
          Include Unmonitored
        </label>
        <label style={{ display: "inline-flex", gap: "0.25rem", alignItems: "center" }}>
          <input
            type="checkbox"
            checked={premieresOnly}
            onChange={(e) => setPremieresOnly(e.target.checked)}
          />
          Premieres Only
        </label>
        <label style={{ display: "inline-flex", gap: "0.25rem", alignItems: "center" }}>
          <input
            type="checkbox"
            checked={finalesOnly}
            onChange={(e) => setFinalesOnly(e.target.checked)}
          />
          Finales Only
        </label>
        <button
          type="button"
          onClick={() => {
            void navigator.clipboard?.writeText(icsUrl);
            setCopied(true);
          }}
        >
          {copied ? "Copied .ics URL" : "Copy iCalendar (.ics) Feed URL"}
        </button>
      </div>

      {events.length === 0 ? (
        <p>No episodes airing in the selected calendar window.</p>
      ) : (
        <div style={{ display: "grid", gap: "0.5rem" }}>
          {events.map((ev) => (
            <div
              key={ev.episode_id}
              style={{
                borderLeft: `4px solid ${STATUS_COLOR[ev.status] ?? "#06b6d4"}`,
                borderTop: "1px solid #334155",
                borderRight: "1px solid #334155",
                borderBottom: "1px solid #334155",
                borderRadius: 6,
                padding: "0.6rem 0.75rem",
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                gap: "0.5rem",
              }}
            >
              <div>
                <strong>{ev.series_title}</strong> — {ev.episode_code} · {ev.episode_title}
                {ev.is_premiere && (
                  <span style={{ marginLeft: 8, color: "#22d3ee", fontWeight: 600 }}>
                    [Premiere]
                  </span>
                )}
                {ev.is_finale && (
                  <span style={{ marginLeft: 8, color: "#f59e0b", fontWeight: 600 }}>
                    [Finale]
                  </span>
                )}
                <div style={{ fontSize: "0.8rem", opacity: 0.8 }}>
                  {new Date(ev.air_date_utc).toLocaleString()} · {ev.network || "Unknown Network"}
                </div>
              </div>
              <span
                style={{
                  color: STATUS_COLOR[ev.status] ?? "#06b6d4",
                  fontWeight: 600,
                  textTransform: "capitalize",
                }}
              >
                {ev.status}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
