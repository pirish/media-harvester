import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { NotificationsPanel } from "../components/NotificationsPanel";

const MOCK_CATALOG = [
  {
    plugin_id: "notifications.plex",
    name: "Plex Media Server",
    version: "1.0.0",
    author: "Media Harvester",
    description: "Triggers read-only Plex scans.",
    source: "builtin",
    api_version: 1,
    config_schema: {
      type: "object",
      properties: {
        base_url: { type: "string", title: "Plex Server URL" },
        plex_token: { type: "string", title: "X-Plex-Token", writeOnly: true },
      },
      required: ["base_url", "plex_token"],
    },
    ui_fields: [
      {
        key: "base_url",
        label: "Plex Server URL",
        field_type: "string",
        order: 1,
        required: true,
        secret: false,
        placeholder: "http://localhost:32400",
        help_text: null,
        default: null,
        options: null,
        visible_when: null,
      },
      {
        key: "plex_token",
        label: "X-Plex-Token",
        field_type: "secret",
        order: 2,
        required: true,
        secret: true,
        placeholder: null,
        help_text: null,
        default: null,
        options: null,
        visible_when: null,
      },
    ],
    supported_triggers: ["on_import", "on_upgrade", "on_rename", "on_delete"],
    default_triggers: ["on_import", "on_upgrade", "on_rename", "on_delete"],
    default_debounce_seconds: 5.0,
    supports_path_mapping: true,
    requires_admin: false,
    available: true,
    unavailable_reason: null,
  },
  {
    plugin_id: "notifications.custom_script",
    name: "Custom Script",
    version: "1.0.0",
    author: "Media Harvester",
    description: "Disabled by default.",
    source: "builtin",
    api_version: 1,
    config_schema: { type: "object", properties: {} },
    ui_fields: [],
    supported_triggers: ["on_import"],
    default_triggers: ["on_import"],
    default_debounce_seconds: 0.0,
    supports_path_mapping: true,
    requires_admin: true,
    available: false,
    unavailable_reason: "Disabled by default. Start instance with HARVESTER_ALLOW_CUSTOM_SCRIPTS=true.",
  },
];

const MOCK_DELIVERIES = [
  {
    delivery_id: "deliv-1",
    instance_id: "inst-1",
    target_name: "Living Room Plex",
    plugin_id: "notifications.plex",
    event_id: "evt-1",
    trigger: "on_import",
    media_type: "movies",
    coalesce_key: "movies:on_import:/movies/Dune",
    coalesced_count: 1,
    status: "failed",
    attempt_count: 3,
    max_attempts: 3,
    next_retry_at: null,
    latency_ms: 42,
    error_message: "Connection refused",
    created_at: "2026-12-02T00:00:00Z",
    completed_at: "2026-12-02T00:01:00Z",
  },
];

describe("NotificationsPanel", () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it("renders dynamic plugin schema form, path mappings, draft test, and delivery retry", async () => {
    const targets: unknown[] = [];
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      const method = init?.method ?? "GET";

      if (url.endsWith("/api/v1/notifications/catalog")) {
        return new Response(JSON.stringify(MOCK_CATALOG), { status: 200 });
      }
      if (url.includes("/api/v1/notifications/targets/test-draft") && method === "POST") {
        return new Response(
          JSON.stringify({ ok: true, message: "Connected to Plex (2 sections)", latency_ms: 14, details: {} }),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/notifications/targets") && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}"));
        const created = {
          instance_id: "inst-new",
          plugin_id: body.plugin_id,
          plugin_name: "Plex Media Server",
          display_name: body.display_name,
          enabled: true,
          media_types: body.media_types,
          triggers: body.triggers,
          tags: body.tags,
          path_mappings: body.path_mappings,
          debounce_seconds: body.debounce_seconds,
          supports_path_mapping: true,
          requires_admin: false,
          settings: { base_url: body.settings.base_url, plex_token: "********" },
          secret_fields_set: ["plex_token"],
          circuit_state: "closed",
          last_error: null,
          created_at: "2026-12-02T00:00:00Z",
          updated_at: "2026-12-02T00:00:00Z",
        };
        targets.push(created);
        return new Response(JSON.stringify(created), { status: 201 });
      }
      if (url.includes("/api/v1/notifications/targets") && method === "GET") {
        return new Response(JSON.stringify(targets), { status: 200 });
      }
      if (url.includes("/api/v1/notifications/deliveries/deliv-1/retry") && method === "POST") {
        MOCK_DELIVERIES[0].status = "delivered";
        return new Response(JSON.stringify(MOCK_DELIVERIES[0]), { status: 200 });
      }
      if (url.includes("/api/v1/notifications/deliveries")) {
        return new Response(JSON.stringify(MOCK_DELIVERIES), { status: 200 });
      }
      return new Response("Not Found", { status: 404 });
    });

    render(<NotificationsPanel enabledMediaTypes={["movies", "music"]} isAdmin={true} />);

    // Wait for initial load and verify failed delivery appears with Retry button
    expect(await screen.findByText("Living Room Plex")).toBeTruthy();
    expect(screen.getByText("Connection refused")).toBeTruthy();

    // Trigger manual retry
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toContain('status is now "delivered"');
    });

    // Open Add Notification Target form
    fireEvent.click(screen.getByRole("button", { name: "Add Notification Target" }));

    // Verify dynamic schema fields + path mapping editor rendered
    expect(await screen.findByLabelText(/Plex Server URL/i)).toBeTruthy();
    expect(screen.getByText(/Remote Path Mappings/i)).toBeTruthy();

    // Add a path mapping row
    fireEvent.click(screen.getByRole("button", { name: "Add Path Mapping" }));
    fireEvent.change(screen.getByLabelText("From Prefix 1"), {
      target: { value: "/data/movies" },
    });
    fireEvent.change(screen.getByLabelText("To Prefix 1"), {
      target: { value: "/movies" },
    });

    // Fill dynamic settings and test draft
    fireEvent.change(screen.getByLabelText(/Plex Server URL/i), {
      target: { value: "http://plex:32400" },
    });
    fireEvent.change(screen.getByLabelText(/X-Plex-Token/i), {
      target: { value: "secret-plex-123" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Test Connection" }));
    expect(await screen.findByText(/Connected to Plex/i)).toBeTruthy();

    // Save target and verify it appears in table
    fireEvent.click(screen.getByRole("button", { name: "Save Target" }));
    await waitFor(() => {
      expect(screen.getByText(/Created notification target/i)).toBeTruthy();
    });

    expect(fetchMock).toHaveBeenCalled();
  });
});
