import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { WorkspaceDescriptor } from "../../../api/client";
import MusicWorkspace from "../index";

const MUSIC_WORKSPACE: WorkspaceDescriptor = {
  media_type: "music",
  display_name: "Music",
  icon: "music",
  accent_color: "#10b981",
  accent_name: "emerald",
  workspace_path: "/music",
  route_prefix: "/api/v1/music",
  settings_scope: "music",
};

describe("MusicWorkspace", () => {
  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/music/artists")) {
          return new Response(
            JSON.stringify([
              {
                id: "artist-1",
                musicbrainz_artist_id: "056e4f3e-d505-4dad-8ec1-d04f521cbb56",
                name: "Daft Punk",
                sort_name: "Daft Punk",
                disambiguation: "French electronic duo",
                artist_type: "Group",
                status: "ended",
                genres: ["electronic"],
                tags: [],
                is_various_artists: false,
                is_local_unlinked: false,
                monitored: true,
                monitor_policy: "all",
                quality_profile_id: "qp-lossless",
                metadata_profile_id: "mp-std",
                root_folder_id: "rf-1",
                folder_path: "/music/Daft Punk",
                album_count: 4,
                monitored_album_count: 2,
                owned_album_count: 1,
                total_track_count: 12,
                owned_track_count: 12,
                size_on_disk_bytes: 320000000,
                created_at: "2026-12-02T00:00:00Z",
                updated_at: "2026-12-02T00:00:00Z",
              },
            ]),
            { status: 200 }
          );
        }
        if (url.endsWith("/api/v1/music/quality-profiles")) {
          return new Response(
            JSON.stringify([
              {
                profile_id: "qp-lossless",
                media_type: "music",
                name: "Lossless",
                cutoff_quality_id: "flac_16bit",
                is_default: true,
                items: [],
              },
            ]),
            { status: 200 }
          );
        }
        if (url.endsWith("/api/v1/music/metadata-profiles")) {
          return new Response(
            JSON.stringify([
              {
                id: "mp-std",
                name: "Standard (Album + EP)",
                primary_types: ["Album", "EP"],
                allowed_secondary_types: ["Studio"],
                excluded_secondary_types: ["Live", "Compilation"],
                is_default: true,
                artist_count: 1,
                created_at: "2026-12-02T00:00:00Z",
                updated_at: "2026-12-02T00:00:00Z",
              },
            ]),
            { status: 200 }
          );
        }
        if (url.endsWith("/api/v1/music/root-folders")) {
          return new Response(
            JSON.stringify([
              {
                id: "rf-1",
                path: "/music",
                label: "Primary Music",
                is_default: true,
                accessible: true,
                free_space_bytes: 1000000000,
                total_space_bytes: 2000000000,
                artist_count: 1,
                created_at: "2026-12-02T00:00:00Z",
                updated_at: "2026-12-02T00:00:00Z",
              },
            ]),
            { status: 200 }
          );
        }
        if (url.endsWith("/api/v1/music/settings")) {
          return new Response(
            JSON.stringify({
              artist_folder_format: "{Artist Name}",
              album_folder_format: "{Album Title} ({Release Year})",
              standard_track_format: "{Track:00} - {Track Title}",
              multi_disc_track_format: "Disc {Medium:00}/{Track:00} - {Track Title}",
              various_artists_track_format: "{Track:00} - {Track Artist} - {Track Title}",
              colon_replacement: "space_dash",
              companion_file_extensions: [".lrc", ".cue", ".log"],
              updated_at: "2026-12-02T00:00:00Z",
            }),
            { status: 200 }
          );
        }
        if (url.endsWith("/api/v1/music/naming/preview")) {
          return new Response(
            JSON.stringify({
              examples: [
                {
                  scenario: "Single-Disc Studio Album",
                  template_used: "standard_track_format",
                  relative_path: "Daft Punk/Discovery (2001)/01 - One More Time.flac",
                },
              ],
            }),
            { status: 200 }
          );
        }
        if (url.endsWith("/api/v1/plugins/instances")) {
          return new Response(
            JSON.stringify([
              {
                instance_id: "mb-1",
                plugin_id: "musicbrainz",
                display_name: "MusicBrainz",
                category: "metadata",
                enabled: true,
                settings: {
                  base_url: "https://musicbrainz.org/ws/2",
                  rate_limit_per_second: 1.0,
                },
              },
            ]),
            { status: 200 }
          );
        }
        return new Response(JSON.stringify([]), { status: 200 });
      })
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("renders emerald Music workspace, Artist Library, Bulk Edit toolbar, and isolated Music Settings", async () => {
    render(<MusicWorkspace workspace={MUSIC_WORKSPACE} isAdmin={true} />);

    expect(screen.getByTestId("workspace-music")).toBeTruthy();
    await waitFor(() => {
      expect(screen.getByText("Daft Punk")).toBeTruthy();
    });

    // Selecting an artist reveals atomic Bulk Edit toolbar
    const checkbox = screen.getByLabelText("Select Daft Punk");
    fireEvent.click(checkbox);
    expect(screen.getByTestId("music-bulk-toolbar")).toBeTruthy();

    // Switch to Music Settings tab and verify Metadata Profiles, Naming Preview & MusicBrainz Mirror
    fireEvent.click(screen.getByRole("button", { name: "Music Settings" }));
    await waitFor(() => {
      expect(screen.getByText("Standard (Album + EP)")).toBeTruthy();
      expect(screen.getByText(/Daft Punk\/Discovery \(2001\)\/01 - One More Time\.flac/)).toBeTruthy();
      expect(screen.getByLabelText("MusicBrainz Base URL")).toBeTruthy();
    });
  });
});
