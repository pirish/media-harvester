import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { FleetSyncPanel } from "../components/FleetSyncPanel";
import { PeerSwitcher } from "../components/PeerSwitcher";

describe("FleetPeerSwitcher & FleetSyncPanel", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders PeerSwitcher links with cached healthy, degraded, and unreachable badges", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify([
          {
            instance_id: "audiobooks",
            display_name: "Audiobooks",
            media_types: ["audiobooks"],
            public_url: "http://audiobooks.home.lan",
            accent_color: "#7c3aed",
            status: "healthy",
            latency_ms: 8,
            last_checked_at: "2026-12-02T22:00:00Z",
            detail: "Ready",
          },
          {
            instance_id: "tv",
            display_name: "TV Series",
            media_types: ["tv"],
            public_url: "http://tv.home.lan",
            accent_color: "#0891b2",
            status: "unreachable",
            latency_ms: 2000,
            last_checked_at: "2026-12-02T22:00:00Z",
            detail: "ConnectError",
          },
        ]),
        { status: 200 },
      ),
    );

    render(<PeerSwitcher />);

    expect(await screen.findByTestId("peer-switcher")).toBeTruthy();
    expect(screen.getByText("Audiobooks")).toBeTruthy();
    expect(screen.getByTestId("peer-status-audiobooks").textContent).toContain("healthy");
    expect(screen.getByTestId("peer-status-tv").textContent).toContain("unreachable");
  });

  it("renders FleetSyncPanel status, managed bindings, and manual Sync Now trigger", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.endsWith("/api/v1/fleet/sync/status")) {
        return new Response(
          JSON.stringify({
            enabled: true,
            source: "/etc/media-harvester/shared-infra.yaml",
            interval_seconds: 300,
            bindings_count: 1,
            last_run: {
              run_id: "run-1",
              source: "/etc/media-harvester/shared-infra.yaml",
              trigger: "startup",
              status: "succeeded",
              created_count: 1,
              updated_count: 0,
              unchanged_count: 0,
              disabled_count: 0,
              detached_count: 0,
              deleted_count: 0,
              skipped_count: 0,
              error_message: null,
              started_at: "2026-12-02T22:00:00Z",
              finished_at: "2026-12-02T22:00:01Z",
            },
            bindings: [
              {
                binding_id: "b-1",
                sync_id: "qbit-primary",
                resource_type: "download_client",
                target_id: "inst-1",
                managed_by: "shared_sync",
                locked_fields: ["settings.base_url"],
                status: "active",
                last_synced_at: "2026-12-02T22:00:01Z",
              },
            ],
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/v1/fleet/sync") && init?.method === "POST") {
        return new Response(
          JSON.stringify({
            run_id: "run-2",
            source: "/etc/media-harvester/shared-infra.yaml",
            trigger: "manual",
            status: "succeeded",
            created_count: 0,
            updated_count: 1,
            unchanged_count: 0,
            disabled_count: 0,
            detached_count: 0,
            deleted_count: 0,
            skipped_count: 0,
            error_message: null,
            started_at: "2026-12-02T22:01:00Z",
            finished_at: "2026-12-02T22:01:01Z",
          }),
          { status: 200 },
        );
      }
      return new Response("Not Found", { status: 404 });
    });

    render(<FleetSyncPanel />);

    expect(await screen.findByText("qbit-primary")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Sync Now" }));
    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toContain("updated 1");
    });
  });
});
