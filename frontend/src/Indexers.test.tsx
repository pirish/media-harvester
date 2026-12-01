import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { BootstrapResponse, IndexerSummary, MediaSearchResponse } from "./api/client";
import { PluginsPage } from "./pages/PluginsPage";
import { WorkspaceShell } from "./workspaces/WorkspaceShell";

const adminBootstrap: BootstrapResponse = {
  instance_id: "mh-003-ui",
  instance_name: "Media Harvester",
  instance_mode: "multi",
  enabled_media_types: ["movies"],
  workspaces: [
    {
      media_type: "movies",
      display_name: "Movies",
      icon: "film",
      accent_color: "#e11d48",
      accent_name: "crimson",
      route_prefix: "/api/v1/movies",
      settings_scope: "media:movies",
      workspace_path: "/movies",
    },
  ],
  auth_mode: "none",
  rbac_enabled: false,
  setup_required: false,
  oidc_enabled: false,
  local_admin_fallback_enabled: true,
  principal: {
    authenticated: true,
    user_id: null,
    username: "local-admin",
    auth_source: "none",
    role: "admin",
    allowed_media_types: ["movies"],
  },
};

const sampleIndexerSummary: IndexerSummary = {
  instance_id: "idx-1",
  plugin_id: "torznab",
  display_name: "Prowlarr Movies",
  protocol: "torrent",
  enabled: true,
  priority: 10,
  status: "active",
  media_types: ["movies"],
  enable_rss: true,
  enable_automatic_search: true,
  enable_interactive_search: true,
  capabilities: {
    supports_search: true,
    supports_movie_search: true,
    supports_tv_search: false,
    supports_music_search: false,
    supports_book_search: false,
    supports_audio_search: false,
    supported_params: { movie: ["q", "imdbid"] },
    categories: [{ id: "2000", name: "Movies", parent_id: null, subcategories: [] }],
    default_limit: 100,
    max_limit: 200,
    cached_at: "2026-12-01T00:00:00Z",
  },
  quota: {
    instance_id: "idx-1",
    queries_today: 4,
    grabs_today: 1,
    max_daily_queries: 100,
    max_daily_grabs: 20,
    quota_reset_at: "2026-12-02T00:00:00Z",
    paused_until: null,
    pause_reason: null,
  },
  sync_states: [
    {
      instance_id: "idx-1",
      media_type: "movies",
      last_seen_guid: "g-7",
      last_seen_published_at: "2026-11-30T20:00:00Z",
      last_synced_at: "2026-11-30T23:00:00Z",
      last_item_count: 3,
    },
  ],
};

function renderWithQuery(node: React.ReactNode) {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(<QueryClientProvider client={qc}>{node}</QueryClientProvider>);
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("Feature 003 Indexer UI", () => {
  it("renders indexer capabilities, quota, RSS status and routes Test & Refresh Capabilities", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/v1/plugins") {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url === "/api/v1/plugins/instances") {
        return new Response(
          JSON.stringify([
            {
              instance_id: "idx-1",
              plugin_id: "torznab",
              category: "indexers",
              display_name: "Prowlarr Movies",
              enabled: true,
              priority: 10,
              media_types: ["movies"],
              tags: [],
              settings: {},
              secret_fields_set: ["api_key"],
              execution_policy: null,
              status: "active",
              health: {
                instance_id: "idx-1",
                circuit_state: "closed",
                consecutive_failures: 0,
                total_invocations: 1,
                total_failures: 0,
                cooldown_until: null,
                rate_limited_until: null,
                last_success_at: null,
                last_failure_at: null,
                last_error: null,
                last_latency_ms: 42,
              },
              created_at: "2026-12-01T00:00:00Z",
              updated_at: "2026-12-01T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url === "/api/v1/indexers") {
        return new Response(JSON.stringify([sampleIndexerSummary]), { status: 200 });
      }
      if (url === "/api/v1/indexers/idx-1/test" && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            ok: true,
            message: "Connected (torrent)",
            details: {},
            latency_ms: 15,
            capabilities: sampleIndexerSummary.capabilities,
          }),
          { status: 200 },
        );
      }
      if (url === "/api/v1/indexers/idx-1/refresh-capabilities" && init?.method === "POST") {
        return new Response(JSON.stringify(sampleIndexerSummary.capabilities), { status: 200 });
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithQuery(<PluginsPage bootstrap={adminBootstrap} />);

    const meta = await screen.findByTestId("indexer-meta-idx-1");
    expect(meta.textContent).toContain("torrent");
    expect(meta.textContent).toContain("1 cats (search, movie)");
    expect(meta.textContent).toContain("Quota: 4/100 q, 1/20 grabs");
    expect(meta.textContent).toContain("RSS: movies (3)");

    fireEvent.click(screen.getByRole("button", { name: "Test" }));
    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toContain("Connected (torrent)");
    });
    expect(
      fetchMock.mock.calls.some(([u]) => String(u) === "/api/v1/indexers/idx-1/test"),
    ).toBe(true);

    fireEvent.click(screen.getByRole("button", { name: "Refresh Capabilities" }));
    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toContain("Capabilities refreshed");
    });
  });

  it("renders media-scoped InteractiveSearchPanel with Torrent/Usenet flags and partial warnings", async () => {
    const searchResp: MediaSearchResponse = {
      media_type: "movies",
      mode: "interactive",
      indexers_queried: 2,
      indexers_succeeded: 1,
      cache_hits: 0,
      elapsed_ms: 48,
      notice: null,
      warnings: [
        {
          indexer_id: "idx-slow",
          indexer_name: "Slow Tracker",
          code: "PLUGIN_TIMEOUT",
          message: "Plugin execution timed out",
        },
      ],
      candidates: [
        {
          indexer_id: "idx-1",
          indexer_name: "Prowlarr Movies",
          indexer_priority: 10,
          guid: "g-1",
          title: "The.Matrix.1999.2160p.UHD",
          protocol: "torrent",
          size_bytes: 16_106_127_360,
          published_at: "2026-11-30T20:00:00Z",
          age_hours: 4.0,
          download_url: "https://prowlarr.test/dl/1.torrent",
          magnet_uri: null,
          info_hash: "0123456789abcdef0123456789abcdef01234567",
          info_url: null,
          categories: ["2000"],
          seeders: 48,
          leechers: 5,
          grabs: 120,
          download_volume_factor: 0,
          upload_volume_factor: 1,
          minimum_seeders: 5,
          seed_ratio: 1.5,
          seed_time_minutes: 1440,
          flags: ["freeleech"],
          raw_attributes: {},
        },
      ],
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        const url = String(input);
        if (url === "/api/v1/movies/search" && init?.method === "POST") {
          return new Response(JSON.stringify(searchResp), { status: 200 });
        }
        return new Response(JSON.stringify([]), { status: 200 });
      }),
    );

    renderWithQuery(
      <WorkspaceShell
        workspace={adminBootstrap.workspaces[0]}
        tagline="Manage movies"
        hierarchyHint="Movie -> File"
      />,
    );

    const panel = screen.getByTestId("interactive-search-movies");
    expect(panel).toBeTruthy();

    fireEvent.change(screen.getByPlaceholderText("Search movies releases..."), {
      target: { value: "The Matrix" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Search Movies" }));

    const results = await screen.findByTestId("search-results-movies");
    expect(results.textContent).toContain("The.Matrix.1999.2160p.UHD");
    expect(results.textContent).toContain("freeleech");
    expect(results.textContent).toContain("48S / 5L");
    expect(screen.getByTestId("search-warnings").textContent).toContain("Slow Tracker");
  });
});
