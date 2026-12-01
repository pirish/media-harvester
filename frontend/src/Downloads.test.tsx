import { describe, expect, it, vi, beforeEach } from "vitest";
import { render, screen, waitFor, fireEvent } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { BootstrapResponse } from "./api/client";
import { PluginsPage } from "./pages/PluginsPage";
import { InteractiveSearchPanel } from "./components/InteractiveSearchPanel";
import { DownloadActivityPanel } from "./components/DownloadActivityPanel";

function makeBootstrap(role: "admin" | "curator" = "admin"): BootstrapResponse {
  return {
    instance_id: "dl-ui-test",
    instance_name: "Harvester",
    instance_mode: "multi",
    auth_mode: "forms",
    rbac_enabled: true,
    setup_required: false,
    oidc_enabled: false,
    local_admin_fallback_enabled: false,
    enabled_media_types: ["movies", "audiobooks"],
    workspaces: [
      {
        media_type: "movies",
        display_name: "Movies",
        icon: "film",
        accent_color: "#f59e0b",
        accent_name: "amber",
        route_prefix: "/api/v1/movies",
        settings_scope: "media:movies",
        workspace_path: "/movies",
      },
    ],
    principal: {
      authenticated: true,
      user_id: "u1",
      username: role,
      auth_source: "forms",
      role,
      allowed_media_types: ["movies"],
    },
  };
}

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("Feature 004 Download Client UI", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it("renders download client badges, routes saved Test to /api/v1/download-clients/{id}/test, and enforces admin-only Remote Path Mapping editor", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url === "/api/v1/plugins") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/v1/plugins/instances") {
        return new Response(
          JSON.stringify([
            {
              instance_id: "qbt-1",
              plugin_id: "qbittorrent",
              category: "download_clients",
              display_name: "Primary qBT",
              enabled: true,
              priority: 10,
              media_types: ["movies"],
              tags: [],
              settings: { url: "http://qbittorrent:8080" },
              secret_fields_set: ["password"],
              execution_policy: null,
              status: "active",
              health: {
                instance_id: "qbt-1",
                circuit_state: "closed",
                consecutive_failures: 0,
                total_invocations: 1,
                total_failures: 0,
                cooldown_until: null,
                rate_limited_until: null,
                last_success_at: null,
                last_failure_at: null,
                last_error: null,
                last_latency_ms: 12,
              },
              created_at: "2026-01-01T00:00:00Z",
              updated_at: "2026-01-01T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/indexers") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/v1/download-clients") {
        return new Response(
          JSON.stringify([
            {
              instance_id: "qbt-1",
              plugin_id: "qbittorrent",
              display_name: "Primary qBT",
              protocol: "torrent",
              enabled: true,
              priority: 10,
              status: "active",
              media_types: ["movies"],
              host: "qbittorrent",
              categories_by_media_type: { movies: "harvester-movies" },
              remove_completed: false,
              remove_failed: false,
              remove_data: true,
              capabilities: {
                supports_categories: true,
                supports_tags: true,
                supports_priority: true,
                supports_paused_start: true,
                supports_seed_limits: true,
                supports_remove_with_data: true,
                supports_history: false,
              },
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/download-clients/qbt-1/test" && method === "POST") {
        return new Response(
          JSON.stringify({
            ok: true,
            message: "Connected to qBittorrent Web API 2.9.3.",
            details: {},
            latency_ms: 10,
            categories: ["harvester-movies"],
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v1/remote-path-mappings" && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              mapping_id: "rpm-1",
              host: "qbittorrent",
              remote_path: "/downloads/",
              local_path: "/mnt/nas/downloads/",
              created_at: "2026-01-01T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/remote-path-mappings" && method === "POST") {
        return new Response(
          JSON.stringify({
            mapping_id: "rpm-2",
            host: "sabnzbd",
            remote_path: "/complete/",
            local_path: "/mnt/sab/",
            created_at: "2026-01-01T00:00:00Z",
          }),
          { status: 201 },
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const { unmount } = renderWithQuery(<PluginsPage bootstrap={makeBootstrap("admin")} />);

    await waitFor(() => {
      expect(screen.getByTestId("download-client-meta-qbt-1")).toHaveTextContent("torrent");
      expect(screen.getByTestId("download-client-meta-qbt-1")).toHaveTextContent(
        "movies=harvester-movies",
      );
      expect(screen.getByTestId("download-client-meta-qbt-1")).toHaveTextContent("completed:off");
    });

    // Click saved Test button -> must call /api/v1/download-clients/qbt-1/test
    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("Connected to qBittorrent Web API 2.9.3");
    });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/download-clients/qbt-1/test",
      expect.objectContaining({ method: "POST" }),
    );

    // Admin sees Add Path Mapping button
    expect(screen.getByRole("button", { name: "Add Path Mapping" })).toBeInTheDocument();
    unmount();

    // Non-admin curator sees read-only Remote Path Mappings (no Add Path Mapping button)
    renderWithQuery(<PluginsPage bootstrap={makeBootstrap("curator")} />);
    await waitFor(() => {
      expect(screen.getByTestId("remote-path-mappings-card")).toHaveTextContent("/mnt/nas/downloads/");
    });
    expect(screen.queryByRole("button", { name: "Add Path Mapping" })).not.toBeInTheDocument();
  });

  it("grabs a search candidate interactively via POST /api/v1/movies/grab", async () => {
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
                guid: "g-1",
                title: "The.Matrix.1999.1080p",
                protocol: "torrent",
                size_bytes: 2_000_000_000,
                published_at: null,
                age_hours: 12,
                download_url: "http://idx/matrix.torrent",
                magnet_uri: "magnet:?xt=urn:btih:0123456789abcdef0123456789abcdef01234567",
                info_hash: "0123456789abcdef0123456789abcdef01234567",
                info_url: null,
                categories: ["2000"],
                seeders: 42,
                leechers: 2,
                grabs: 100,
                download_volume_factor: 0,
                upload_volume_factor: 1,
                minimum_seeders: null,
                seed_ratio: null,
                seed_time_minutes: null,
                flags: ["freeleech"],
                raw_attributes: {},
              },
            ],
            warnings: [],
            notice: null,
            indexers_queried: 1,
            indexers_succeeded: 1,
            cache_hits: 0,
            elapsed_ms: 40,
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/grab" && init?.method === "POST") {
        const body = JSON.parse(String(init.body));
        expect(body.is_interactive).toBe(true);
        return new Response(
          JSON.stringify({
            download_id: "dl-1",
            media_type: "movies",
            media_item_id: null,
            client_instance_id: "qbt-1",
            client_name: "Primary qBT",
            external_download_id: "0123456789abcdef0123456789abcdef01234567",
            indexer_id: "idx-1",
            release_guid: "g-1",
            release_title: "The.Matrix.1999.1080p",
            protocol: "torrent",
            info_hash: "0123456789abcdef0123456789abcdef01234567",
            size_bytes: 2_000_000_000,
            category: "harvester-movies",
            status: "queued",
            progress_percent: 0,
            eta_seconds: null,
            remote_output_path: null,
            mapped_local_path: null,
            seeding_complete: false,
            is_orphan: false,
            is_interactive: true,
            delay_until: null,
            failure_reason: null,
            warnings: [],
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
      target: { value: "The Matrix" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search Movies" }));

    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Grab" })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole("button", { name: "Grab" }));

    await waitFor(() => {
      expect(screen.getByTestId("grab-status-banner")).toHaveTextContent(
        'Grabbed "The.Matrix.1999.1080p" via Primary qBT (queued).',
      );
    });
  });

  it("renders Queue, Blocklist, and Delay Profiles in DownloadActivityPanel and supports Sync + Remove + Delay Profile creation", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = init?.method ?? "GET";
      if (url.startsWith("/api/v1/movies/queue") && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              download_id: "dl-1",
              media_type: "movies",
              media_item_id: null,
              client_instance_id: "qbt-1",
              client_name: "Primary qBT",
              external_download_id: "hash1",
              indexer_id: "idx-1",
              release_guid: "g-1",
              release_title: "Dune.2021.2160p",
              protocol: "torrent",
              info_hash: "hash1",
              size_bytes: 5_000_000_000,
              category: "harvester-movies",
              status: "downloading",
              progress_percent: 62.5,
              eta_seconds: 180,
              remote_output_path: "/downloads/Dune",
              mapped_local_path: "/mnt/nas/Dune",
              seeding_complete: false,
              is_orphan: false,
              is_interactive: true,
              delay_until: null,
              failure_reason: null,
              warnings: [],
              created_at: "2026-01-01T00:00:00Z",
              updated_at: "2026-01-01T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/queue/sync" && method === "POST") {
        return new Response(
          JSON.stringify({
            media_type: "movies",
            clients_polled: 1,
            promoted_from_delay: 0,
            completed_ready: 1,
            failed_handled: 0,
            import_blocked: 0,
            orphans_detected: 0,
            warnings: [],
          }),
          { status: 200 },
        );
      }
      if (url.startsWith("/api/v1/movies/queue/dl-1") && method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      if (url === "/api/v1/movies/blocklist" && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              entry_id: "bl-1",
              media_type: "movies",
              media_item_id: null,
              indexer_id: "idx-1",
              release_guid: "bad-1",
              info_hash: null,
              release_title: "Corrupt.Release.2024",
              protocol: "usenet",
              size_bytes: 1000,
              reason: "CRC error",
              created_at: "2026-01-01T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/delay-profiles" && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              profile_id: "dp-default",
              media_type: "movies",
              name: "Default",
              preferred_protocol: "usenet",
              usenet_delay_minutes: 0,
              torrent_delay_minutes: 0,
              bypass_if_highest_quality: true,
              bypass_if_above_custom_format_score: null,
              tags: [],
              priority: 100,
              enabled: true,
              is_default: true,
              created_at: "2026-01-01T00:00:00Z",
              updated_at: "2026-01-01T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/movies/delay-profiles" && method === "POST") {
        return new Response(
          JSON.stringify({
            profile_id: "dp-2",
            media_type: "movies",
            name: "Prefer Usenet 4K",
            preferred_protocol: "usenet",
            usenet_delay_minutes: 0,
            torrent_delay_minutes: 15,
            bypass_if_highest_quality: true,
            bypass_if_above_custom_format_score: null,
            tags: ["4k"],
            priority: 10,
            enabled: true,
            is_default: false,
            created_at: "2026-01-01T00:00:00Z",
            updated_at: "2026-01-01T00:00:00Z",
          }),
          { status: 201 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithQuery(<DownloadActivityPanel mediaType="movies" displayName="Movies" />);

    await waitFor(() => {
      expect(screen.getByText("Dune.2021.2160p")).toBeInTheDocument();
      expect(screen.getByText("62.5%")).toBeInTheDocument();
      expect(screen.getByText("3m")).toBeInTheDocument();
      expect(screen.getByText("Corrupt.Release.2024")).toBeInTheDocument();
      expect(screen.getByText("Default")).toBeInTheDocument();
    });

    // Sync queue
    fireEvent.click(screen.getByRole("button", { name: "Sync Queue" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("Synced 1 client(s): 1 ready");
    });

    // Remove queue item (blocklist defaults to checked)
    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/movies/queue/dl-1?blocklist=true",
        expect.objectContaining({ method: "DELETE" }),
      );
    });

    // Create Delay Profile
    fireEvent.change(screen.getByPlaceholderText("Prefer Usenet 4K"), {
      target: { value: "Prefer Usenet 4K" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Add Delay Profile" }));
    await waitFor(() => {
      expect(screen.getByRole("status")).toHaveTextContent("Delay Profile created.");
    });
  });
});
