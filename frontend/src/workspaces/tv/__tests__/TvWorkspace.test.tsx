import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { WorkspaceDescriptor } from "../../../api/client";
import TvWorkspace from "../index";

const TV_WORKSPACE: WorkspaceDescriptor = {
  media_type: "tv",
  display_name: "TV Series",
  icon: "tv",
  accent_color: "#06b6d4",
  accent_name: "cyan",
  workspace_path: "/tv",
  route_prefix: "/api/v1/tv",
  settings_scope: "tv",
};

describe("TvWorkspace", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/tv/series")) {
          return new Response(
            JSON.stringify([
              {
                id: "series-1",
                title: "The Expanse",
                sort_title: "expanse",
                year: 2015,
                series_type: "standard",
                status: "continuing",
                network: "Prime Video",
                overview: "Sci-fi epic",
                genres: ["Sci-Fi"],
                monitored: true,
                monitor_new_seasons: "all",
                season_folder: true,
                folder_path: "/tv/The Expanse (2015)",
                tags: [],
                season_count: 2,
                total_episodes: 10,
                monitored_episodes: 10,
                downloaded_episodes: 8,
                percent_complete: 80,
                size_bytes: 1024,
                added_at: "2026-12-01T00:00:00Z",
              },
            ]),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/tv/series/series-1")) {
          return new Response(
            JSON.stringify({
              id: "series-1",
              title: "The Expanse",
              sort_title: "expanse",
              year: 2015,
              series_type: "standard",
              status: "continuing",
              network: "Prime Video",
              overview: "Sci-fi epic",
              genres: ["Sci-Fi"],
              alternate_titles: [],
              monitored: true,
              monitor_new_seasons: "all",
              season_folder: true,
              folder_path: "/tv/The Expanse (2015)",
              tags: [],
              season_count: 1,
              total_episodes: 2,
              monitored_episodes: 2,
              downloaded_episodes: 1,
              percent_complete: 50,
              size_bytes: 1024,
              added_at: "2026-12-01T00:00:00Z",
              seasons: [
                {
                  id: "season-1",
                  series_id: "series-1",
                  season_number: 1,
                  title: "Season 1",
                  overview: "",
                  monitored: true,
                  total_episodes: 2,
                  monitored_episodes: 2,
                  downloaded_episodes: 1,
                  percent_complete: 50,
                  size_bytes: 1024,
                  episodes: [
                    {
                      id: "ep-1",
                      series_id: "series-1",
                      season_id: "season-1",
                      season_number: 1,
                      episode_number: 1,
                      title: "Dulcinea",
                      overview: "",
                      monitored: true,
                      has_file: true,
                      status: "downloaded",
                    },
                  ],
                },
              ],
              episode_files: [],
              scene_mappings: [],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/tv/preferences")) {
          return new Response(
            JSON.stringify({
              standard_episode_format:
                "{Series Title} - S{Season:00}E{Episode:00} - {Episode Title} [{Quality Full}]",
              daily_episode_format: "{Series Title} - {Air Date} - {Episode Title} [{Quality Full}]",
              anime_episode_format:
                "{Series Title} - S{Season:00}E{Episode:00} - {Absolute:000} - {Episode Title} [{Quality Full}]",
              series_folder_format: "{Series Title} ({Series Year})",
              season_folder_format: "Season {Season:00}",
              specials_folder_format: "Specials",
              multi_episode_style: "extend",
              import_unmonitored_in_season_pack: false,
              season_pack_min_eligibility_percent: 75,
              unmonitor_deleted_episodes: false,
              import_extra_subtitles: true,
              extra_subtitle_extensions: [".srt", ".ass", ".sub", ".idx"],
              tv_indexer_categories: ["5000"],
              anime_indexer_categories: ["5070"],
              updated_at: "2026-12-02T00:00:00Z",
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/tv/preferences/naming-preview")) {
          return new Response(
            JSON.stringify({
              series_folder: "The Expanse - Origins (2015)",
              season_folder: "Season 01",
              specials_folder: "Specials",
              standard_single: "The Expanse - S01E05 - Back to the Butcher [WEBDL-1080p].mkv",
              standard_multi: "The Expanse - S01E01-02-03 - Dulcinea [Bluray-1080p].mkv",
              daily_episode: "The Late Briefing - 2026-11-15 - Orbital Summit Recap [WEBDL-1080p].mkv",
              anime_single: "Frieren - S02E14 - 042 - The Northern Plateau [Bluray-1080p].mkv",
              anime_multi: "Frieren - S01E01-02 - 001-002 - The Journey's End [Bluray-1080p].mkv",
              multi_episode_style: "extend",
            }),
            { status: 200 },
          );
        }
        return new Response(JSON.stringify([]), { status: 200 });
      }),
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders cyan TV workspace, opens Series Detail, and navigates tabs cleanly", async () => {
    render(<TvWorkspace workspace={TV_WORKSPACE} isAdmin={true} />);
    expect(screen.getByTestId("workspace-tv")).toBeTruthy();

    await waitFor(() => {
      expect(screen.getByText("The Expanse")).toBeTruthy();
    });

    // Open Series Detail and verify collapsible season & episode row
    fireEvent.click(screen.getByText("The Expanse"));
    await waitFor(() => {
      expect(screen.getByText("Dulcinea")).toBeTruthy();
    });

    // Navigate to TV Settings and verify live dry-run naming preview + split categories
    fireEvent.click(screen.getByRole("button", { name: "TV Settings" }));
    await waitFor(() => {
      expect(screen.getByText(/Live Dry-Run Naming Preview/i)).toBeTruthy();
      expect(screen.getByText(/The Expanse - S01E01-02-03/)).toBeTruthy();
    });

    // Navigate to Calendar & Wanted tabs cleanly
    fireEvent.click(screen.getByRole("button", { name: "Calendar" }));
    expect(screen.getByRole("button", { name: /Copy iCalendar/i })).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Wanted" }));
    expect(screen.getByRole("button", { name: "Missing Episodes" })).toBeTruthy();
  });
});
