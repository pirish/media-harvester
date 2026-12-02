import { useEffect, useState } from "react";
import {
  audiobooksApi,
  formatDurationMinutes,
  type AudiobookCalendarEvent,
} from "./api";

interface Props {
  onOpenBook: (id: string) => void;
}

export function CalendarView({ onOpenBook }: Props) {
  const [events, setEvents] = useState<AudiobookCalendarEvent[]>([]);
  const [includeUnmonitored, setIncludeUnmonitored] = useState(false);
  const [view, setView] = useState<"agenda" | "month" | "week">("agenda");

  useEffect(() => {
    void audiobooksApi
      .listCalendar(includeUnmonitored)
      .then((res) => setEvents(Array.isArray(res) ? res : []))
      .catch(() => setEvents([]));
  }, [includeUnmonitored]);

  const icsUrl = `/api/v1/audiobooks/calendar.ics?include_unmonitored=${includeUnmonitored}`;

  return (
    <section aria-label="Audiobooks Calendar">
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
        <h3 style={{ margin: 0 }}>Audiobooks Calendar ({view})</h3>
        <div style={{ display: "flex", gap: "0.5rem", alignItems: "center" }}>
          <button type="button" onClick={() => setView("agenda")}>
            Agenda
          </button>
          <button type="button" onClick={() => setView("week")}>
            Week
          </button>
          <button type="button" onClick={() => setView("month")}>
            Month
          </button>
          <label>
            <input
              type="checkbox"
              checked={includeUnmonitored}
              onChange={(e) => setIncludeUnmonitored(e.target.checked)}
            />{" "}
            Include Unmonitored
          </label>
          <a href={icsUrl} target="_blank" rel="noreferrer">
            iCalendar (.ics) Feed
          </a>
        </div>
      </div>

      {events.length === 0 ? (
        <p>No upcoming or recent audiobook release dates in range.</p>
      ) : (
        <ul style={{ listStyle: "none", padding: 0, display: "grid", gap: "0.5rem", marginTop: "0.75rem" }}>
          {events.map((ev) => (
            <li
              key={`${ev.audiobook_id}-${ev.release_date}`}
              style={{
                border: "1px solid #334155",
                borderLeft: "4px solid #8b5cf6",
                borderRadius: 6,
                padding: "0.5rem 0.75rem",
              }}
            >
              <strong>{ev.release_date}</strong> —{" "}
              <button type="button" onClick={() => onOpenBook(ev.audiobook_id)}>
                {ev.title}
              </button>{" "}
              by {ev.author_name}
              <div style={{ fontSize: "0.85rem", opacity: 0.85 }}>
                Narrator: {ev.narrators.join(", ") || "TBA"} · Runtime:{" "}
                {formatDurationMinutes(ev.duration_minutes)} · Status: {ev.status}
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
