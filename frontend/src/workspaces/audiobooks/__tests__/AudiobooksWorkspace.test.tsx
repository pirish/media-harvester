import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import AudiobooksWorkspace from "../index";

const MOCK_WORKSPACE = {
  media_type: "audiobooks" as const,
  display_name: "Audiobooks",
  icon: "headphones",
  accent_color: "#8b5cf6",
  accent_name: "violet",
  route_prefix: "/api/v1/audiobooks",
  workspace_path: "/audiobooks",
  ui_route: "/audiobooks",
  settings_scope: "media:audiobooks",
};

const SAMPLE_BOOKS = [
  {
    id: "ab-1",
    author_id: "auth-1",
    author_name: "Andy Weir",
    title: "Project Hail Mary",
    sort_title: "project hail mary",
    series_name: null,
    series_position: null,
    release_date: "2021-05-04",
    release_year: 2021,
    status: "downloaded",
    monitored: true,
    selected_edition_id: "ed-1",
    asin: "B08G9PRS1K",
    narrators: ["Ray Porter"],
    duration_minutes: 970,
    is_abridged: false,
    cover_url: "/api/v1/audiobooks/artwork/cover/ab-1",
    quality_profile_id: "qp-1",
    root_folder_id: "rf-1",
    folder_path: "/audiobooks/Andy Weir/Project Hail Mary (2021)",
    tags: ["sci-fi"],
    has_asset: true,
    asset_format: "M4B",
    asset_file_count: 1,
    asset_has_chapters: true,
    asset_quality_title: "M4B-Chaptered",
    asset_total_size_bytes: 640_000_000,
    asset_total_duration_seconds: 58200,
    added_at: "2026-12-01T00:00:00Z",
  },
];

const SAMPLE_SERIES = [
  {
    series_name: "The Stormlight Archive",
    author_id: "auth-2",
    author_name: "Brandon Sanderson",
    total_books: 5,
    downloaded_books: 3,
    missing_books: 1,
    upcoming_books: 1,
    total_owned_duration_seconds: 450000,
    narrators: ["Michael Kramer", "Kate Reading"],
    books: [],
  },
];

describe("AudiobooksWorkspace", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders violet Audiobooks workspace, library narrator/runtime details, Series, Calendar, and Settings", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      const okJson = (body: unknown) =>
        new Response(JSON.stringify(body), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      if (url.includes("/api/v1/audiobooks/library")) return okJson(SAMPLE_BOOKS);
      if (url.includes("/api/v1/audiobooks/authors")) return okJson([]);
      if (url.includes("/api/v1/audiobooks/quality-profiles"))
        return okJson([
          {
            profile_id: "qp-1",
            media_type: "audiobooks",
            name: "M4B Preferred",
            is_default: true,
            upgrade_allowed: true,
            cutoff_quality_id: "m4b_chaptered",
            items: [],
            format_scores: {},
          },
        ]);
      if (url.includes("/api/v1/audiobooks/root-folders"))
        return okJson([
          {
            id: "rf-1",
            path: "/media/audiobooks",
            label: "Primary",
            is_default: true,
            accessible: true,
            free_space_bytes: 100_000_000_000,
            total_space_bytes: 500_000_000_000,
          },
        ]);
      if (url.includes("/api/v1/audiobooks/series")) return okJson(SAMPLE_SERIES);
      if (url.includes("/api/v1/audiobooks/calendar"))
        return okJson([
          {
            audiobook_id: "ab-2",
            title: "Wind and Truth",
            author_name: "Brandon Sanderson",
            series_name: "The Stormlight Archive",
            series_position: "5",
            narrators: ["Michael Kramer"],
            duration_minutes: 3780,
            release_date: "2026-12-15",
            status: "upcoming",
            monitored: true,
            cover_url: null,
          },
        ]);
      if (url.includes("/api/v1/audiobooks/preferences"))
        return okJson({
          duration_tolerance_percent: 15,
          multi_file_format: "{Book Title} - Part {PartNumber:00}",
          author_folder_format: "{Author Name}",
          default_monitor_mode: "selected_book",
          prefer_unabridged: true,
        });
      if (url.includes("/api/v1/audiobooks/quality-definitions"))
        return okJson([
          {
            definition_id: "qd-1",
            media_type: "audiobooks",
            quality_id: "m4b_chaptered",
            title: "M4B-Chaptered",
            rank: 60,
            sizing_mode: "mb_per_hour",
            min_size: 20,
            preferred_size: 68,
            max_size: 280,
          },
        ]);
      return okJson([]);
    });

    render(<AudiobooksWorkspace workspace={MOCK_WORKSPACE} isAdmin />);

    expect(screen.getByTestId("workspace-audiobooks")).toBeTruthy();
    await waitFor(() => {
      expect(screen.getByText("Project Hail Mary")).toBeTruthy();
    });
    expect(screen.getByText(/Narrator: Ray Porter/)).toBeTruthy();

    // Navigate to Series view
    fireEvent.click(screen.getByRole("button", { name: "Series" }));
    await waitFor(() => {
      expect(screen.getByText("The Stormlight Archive")).toBeTruthy();
      expect(screen.getByText("3 / 5 downloaded")).toBeTruthy();
    });

    // Navigate to Calendar view
    fireEvent.click(screen.getByRole("button", { name: "Calendar" }));
    await waitFor(() => {
      expect(screen.getByText("Wind and Truth")).toBeTruthy();
      expect(screen.getByText(/iCalendar \(\.ics\) Feed/)).toBeTruthy();
    });

    // Navigate to Audiobooks Settings view
    fireEvent.click(screen.getByRole("button", { name: "Audiobooks Settings" }));
    await waitFor(() => {
      expect(screen.getByText("Isolated Audiobooks Settings")).toBeTruthy();
      expect(screen.getByText("mb_per_hour")).toBeTruthy();
    });
  });
});
