import { useEffect, useState } from "react";
import { apiClient, type MovieCalendarEvent } from "../../api/client";

interface CalendarViewProps {
  onSelectMovie: (movieId: string) => void;
}

const MILESTONE_LABELS: Record<MovieCalendarEvent["milestone"], string> = {
  in_cinemas: "In Cinemas",
  digital: "Digital Release",
  physical: "Physical Release",
};

export function CalendarView({ onSelectMovie }: CalendarViewProps) {
  const [mode, setMode] = useState<"month" | "week" | "agenda">("agenda");
  const [includeUnmonitored, setIncludeUnmonitored] = useState(false);
  const [events, setEvents] = useState<MovieCalendarEvent[]>([]);

  useEffect(() => {
    void apiClient
      .fetchMoviesCalendar({ unmonitored: includeUnmonitored })
      .then(setEvents);
  }, [includeUnmonitored]);

  const icsUrl = `/api/v1/movies/calendar.ics?future_days=90&past_days=30${includeUnmonitored ? "&unmonitored=true" : ""}`;

  return (
    <section aria-label="Movies Calendar">
      <div style={{ display: "flex", gap: "0.5rem", marginBottom: "1rem", flexWrap: "wrap", alignItems: "center" }}>
        <div role="group" aria-label="Calendar view mode" style={{ display: "flex", gap: "0.25rem" }}>
          <button type="button" aria-pressed={mode === "month"} onClick={() => setMode("month")}>Month</button>
          <button type="button" aria-pressed={mode === "week"} onClick={() => setMode("week")}>Week</button>
          <button type="button" aria-pressed={mode === "agenda"} onClick={() => setMode("agenda")}>Agenda</button>
        </div>
        <label>
          <input
            type="checkbox"
            checked={includeUnmonitored}
            onChange={(e) => setIncludeUnmonitored(e.target.checked)}
          />{" "}
          Include Unmonitored
        </label>
        <a href={icsUrl} download="media-harvester-movies.ics" style={{ marginLeft: "auto" }}>
          Subscribe / Download iCal (.ics)
        </a>
      </div>

      {events.length === 0 ? (
        <p>No upcoming cinema, digital, or physical movie release milestones found.</p>
      ) : (
        <div style={{ display: "grid", gap: "0.5rem" }}>
          {events.map((ev) => (
            <article
              key={`${ev.movie_id}-${ev.milestone}-${ev.date}`}
              style={{
                display: "flex",
                justifyContent: "space-between",
                alignItems: "center",
                borderLeft: `4px solid ${ev.has_file ? "#16a34a" : ev.monitored ? "#f59e0b" : "#64748b"}`,
                padding: "0.5rem 0.75rem",
                background: "rgba(30, 41, 59, 0.45)",
                borderRadius: "4px",
              }}
            >
              <div>
                <strong>{ev.date}</strong> —{" "}
                <button type="button" onClick={() => onSelectMovie(ev.movie_id)}>
                  {ev.title} {ev.year ? `(${ev.year})` : ""}
                </button>
              </div>
              <small>
                {MILESTONE_LABELS[ev.milestone]} · {ev.status} ({mode})
              </small>
            </article>
          ))}
        </div>
      )}
    </section>
  );
}
