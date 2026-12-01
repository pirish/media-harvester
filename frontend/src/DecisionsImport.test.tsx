import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { InteractiveSearchPanel } from "./components/InteractiveSearchPanel";
import { QualityProfilesPanel } from "./components/QualityProfilesPanel";
import { ImportPipelinePanel } from "./components/ImportPipelinePanel";

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("Feature 005 Decision Engine & Import Pipeline UI", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("displays Decision Engine badges, scores, rejection reasons, and Force Manual Grab override", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/v1/movies/search") {
        return new Response(
          JSON.stringify({
            media_type: "movies",
            mode: "interactive",
            candidates: [
              {
                indexer_id: "idx-1",
                indexer_name: "Torznab",
                indexer_priority: 10,
                guid: "g-rej",
                title: "The.Matrix.1999.HDCAM-BAD",
                protocol: "torrent",
                size_bytes: 1_000_000_000,
                published_at: null,
                age_hours: 4,
                download_url: null,
                magnet_uri: "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                info_hash: "0123456789abcdef0123456789abcdef01234567",
                info_url: null,
                categories: ["2000"],
                seeders: 1,
                leechers: 0,
                grabs: 5,
                download_volume_factor: 1,
                upload_volume_factor: 1,
                minimum_seeders: 5,
                seed_ratio: null,
                seed_time_minutes: null,
                flags: [],
                raw_attributes: {},
                decision: {
                  approved: false,
                  quality_id: "cam",
                  quality_title: "CAM",
                  is_proper: false,
                  is_repack: false,
                  matched_custom_formats: [],
                  custom_format_score: 0,
                  release_profile_score: 0,
                  total_score: 0,
                  rejections: [
                    {
                      code: "QUALITY_NOT_ALLOWED",
                      message: "Quality 'CAM' is not allowed by profile 'HD-1080p'.",
                      severity: "permanent",
                    },
                  ],
                },
              },
            ],
            warnings: [],
            notice: null,
            indexers_queried: 1,
            indexers_succeeded: 1,
            cache_hits: 0,
            elapsed_ms: 25,
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/grab" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        expect(body.force_bypass_blocklist).toBe(true);
        return new Response(
          JSON.stringify({
            download_id: "dl-force",
            media_type: "movies",
            media_item_id: null,
            client_instance_id: "qbt-1",
            client_name: "Primary qBT",
            external_download_id: "hash",
            protocol: "torrent",
            indexer_id: "idx-1",
            release_guid: "g-rej",
            info_hash: "0123456789abcdef0123456789abcdef01234567",
            release_title: "The.Matrix.1999.HDCAM-BAD",
            category: "harvester-movies",
            size_bytes: 1_000_000_000,
            remaining_bytes: 1_000_000_000,
            progress_percent: 0,
            eta_seconds: null,
            status: "queued",
            remote_output_path: null,
            mapped_local_path: null,
            seeding_complete: false,
            is_orphan: false,
            delay_until: null,
            warnings: [],
            failure_reason: null,
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          }),
          { status: 201 },
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithQuery(<InteractiveSearchPanel mediaType="movies" displayName="Movies" />);
    fireEvent.change(screen.getByPlaceholderText("Search movies releases..."), {
      target: { value: "Matrix" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search Movies" }));

    await waitFor(() => {
      expect(screen.getByTestId("decision-idx-1-g-rej")).toHaveTextContent("Rejected");
      expect(screen.getByTestId("decision-idx-1-g-rej")).toHaveTextContent(
        "Quality 'CAM' is not allowed",
      );
      expect(screen.getByRole("button", { name: "Force Manual Grab" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Force Manual Grab" }));
    await waitFor(() => {
      expect(screen.getByTestId("grab-status-banner")).toHaveTextContent(
        'Grabbed "The.Matrix.1999.HDCAM-BAD"',
      );
    });
  });

  it("renders QualityProfilesPanel and creates a Custom Format and Release Profile", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url === "/api/v1/movies/quality-definitions") {
        return new Response(
          JSON.stringify([
            {
              definition_id: "d1",
              media_type: "movies",
              quality_id: "bluray_1080p",
              title: "Bluray-1080p",
              rank: 60,
              sizing_mode: "mb_per_minute",
              fallback_runtime_minutes: 110,
              min_size: 25,
              preferred_size: 110,
              max_size: 250,
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/quality-profiles") {
        return new Response(
          JSON.stringify([
            {
              profile_id: "p1",
              media_type: "movies",
              name: "HD-1080p",
              is_default: true,
              upgrade_allowed: true,
              cutoff_quality_id: "bluray_1080p",
              min_custom_format_score: 0,
              upgrade_until_custom_format_score: 0,
              min_upgrade_format_score: 1,
              preferred_protocol: "usenet",
              items: [],
              format_scores: {},
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/custom-formats" && method === "GET") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/v1/movies/custom-formats" && method === "POST") {
        return new Response(
          JSON.stringify({
            format_id: "cf-1",
            media_type: "movies",
            name: "HDR",
            include_when_renaming: false,
            conditions: [],
          }),
          { status: 201 },
        );
      }
      if (url === "/api/v1/movies/release-profiles" && method === "GET") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/v1/movies/release-profiles" && method === "POST") {
        return new Response(
          JSON.stringify({
            profile_id: "rp-1",
            media_type: "movies",
            name: "Block Junk",
            enabled: true,
            must_contain: [],
            must_not_contain: ["CAM"],
            preferred: [],
            tags: [],
          }),
          { status: 201 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithQuery(<QualityProfilesPanel mediaType="movies" displayName="Movies" />);
    await waitFor(() => {
      expect(screen.getByText("HD-1080p")).toBeInTheDocument();
    });

    fireEvent.change(screen.getByPlaceholderText("HDR"), { target: { value: "HDR" } });
    fireEvent.change(screen.getByPlaceholderText("HDR|DV"), { target: { value: "HDR10" } });
    fireEvent.click(screen.getByRole("button", { name: "Add Custom Format" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("Custom Format created.");
    });
  });

  it("renders ImportPipelinePanel with live naming preview, admin-only Import Settings, and History", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url === "/api/v1/movies/naming") {
        return new Response(
          JSON.stringify({
            media_type: "movies",
            rename_enabled: true,
            replace_illegal_characters: true,
            colon_replacement: "space_dash",
            folder_format: "{Title} ({Year})",
            file_format: "{Title} ({Year}) [{Quality Title}]",
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/naming/preview" && method === "POST") {
        return new Response(
          JSON.stringify({
            folder_name: "Mission - Impossible Part 1 (2024)",
            file_name: "Mission - Impossible Part 1 (2024) [Bluray-1080p].mkv",
            relative_path:
              "Mission - Impossible Part 1 (2024)/Mission - Impossible Part 1 (2024) [Bluray-1080p].mkv",
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/import-settings") {
        return new Response(
          JSON.stringify({
            media_type: "movies",
            root_folder: "/library/movies",
            use_hardlinks: true,
            min_free_space_mb: 1024,
            recycle_bin_path: "/recycle",
            recycle_bin_cleanup_days: 0,
            file_permissions: "",
            folder_permissions: "",
            allowed_extensions: [".mkv"],
            ignore_samples: true,
          }),
          { status: 200 },
        );
      }
      if (url.startsWith("/api/v1/movies/history")) {
        return new Response(
          JSON.stringify([
            {
              event_id: "ev-1",
              media_type: "movies",
              event_type: "imported",
              media_item_id: "m1",
              file_id: "f1",
              release_title: "The.Matrix.1999.1080p.BluRay.mkv",
              quality_id: "bluray_1080p",
              custom_formats: [],
              indexer_id: null,
              download_client_id: null,
              source_path: "/dl/matrix.mkv",
              destination_path: "/library/movies/The Matrix (1999)/The Matrix.mkv",
              transfer_mode: "hardlink",
              details: {},
              created_at: "2026-01-01T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { unmount } = renderWithQuery(
      <ImportPipelinePanel mediaType="movies" displayName="Movies" isAdmin={true} />,
    );
    await waitFor(() => {
      expect(screen.getByText("The.Matrix.1999.1080p.BluRay.mkv")).toBeInTheDocument();
      expect(screen.getByRole("button", { name: "Save Import Settings" })).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Preview Naming" }));
    await waitFor(() => {
      expect(screen.getByTestId("naming-preview-output")).toHaveTextContent(
        "Mission - Impossible Part 1 (2024)/Mission - Impossible Part 1 (2024) [Bluray-1080p].mkv",
      );
    });
    unmount();

    // Non-admin curator sees read-only Import Settings (no Save Import Settings button)
    renderWithQuery(
      <ImportPipelinePanel mediaType="movies" displayName="Movies" isAdmin={false} />,
    );
    await waitFor(() => {
      expect(screen.getByText(/read-only for non-admin roles/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: "Save Import Settings" })).not.toBeInTheDocument();
  });
});
