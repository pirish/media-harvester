import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { DynamicPluginForm } from "./components/DynamicPluginForm";
import { PluginsPage } from "./pages/PluginsPage";
import type { BootstrapResponse, PluginSchemaResponse } from "./api/client";

const SAMPLE_SCHEMA: PluginSchemaResponse = {
  plugin_id: "sample-indexer",
  category: "indexers",
  api_version: 1,
  json_schema: {},
  ui_fields: [
    {
      key: "base_url",
      label: "Indexer URL",
      field_type: "string",
      order: 1,
      required: true,
      secret: false,
      placeholder: "https://indexer.example.com",
      help_text: "Base URL of the tracker.",
      default: null,
      options: null,
      visible_when: null,
    },
    {
      key: "api_key",
      label: "API Key",
      field_type: "secret",
      order: 2,
      required: true,
      secret: true,
      placeholder: null,
      help_text: "Write-only secret.",
      default: null,
      options: null,
      visible_when: null,
    },
    {
      key: "protocol",
      label: "Protocol",
      field_type: "enum",
      order: 3,
      required: false,
      secret: false,
      placeholder: null,
      help_text: null,
      default: "torrent",
      options: ["torrent", "usenet"],
      visible_when: null,
    },
    {
      key: "use_custom_timeout",
      label: "Custom Timeout",
      field_type: "boolean",
      order: 4,
      required: false,
      secret: false,
      placeholder: null,
      help_text: null,
      default: false,
      options: null,
      visible_when: null,
    },
    {
      key: "timeout_seconds",
      label: "Timeout Seconds",
      field_type: "integer",
      order: 5,
      required: false,
      secret: false,
      placeholder: null,
      help_text: null,
      default: 15,
      options: null,
      visible_when: { field: "use_custom_timeout", equals: true },
    },
  ],
};

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("DynamicPluginForm & PluginsPage", () => {
  it("renders fields dynamically, toggles conditional visible_when fields, displays field errors, and runs draft Test Connection", async () => {
    const user = userEvent.setup();
    const onSubmit = vi.fn();
    const onTest = vi.fn();

    render(
      <DynamicPluginForm
        schema={SAMPLE_SCHEMA}
        secretFieldsSet={["api_key"]}
        fieldErrors={{ base_url: ["Input should be a valid URL"] }}
        testResult={{ ok: true, message: "Indexer reachable", details: {}, latency_ms: 42 }}
        onSubmit={onSubmit}
        onTestConnection={onTest}
      />,
    );

    expect(screen.getByLabelText(/Indexer URL/)).toBeInTheDocument();
    expect(screen.getByLabelText(/API Key/)).toHaveAttribute("type", "password");
    expect(screen.getByText("Input should be a valid URL")).toBeInTheDocument();
    expect(screen.queryByLabelText(/Timeout Seconds/)).not.toBeInTheDocument();

    // Toggling boolean reveals conditional visible_when field
    await user.click(screen.getByLabelText("Custom Timeout"));
    expect(screen.getByLabelText(/Timeout Seconds/)).toBeInTheDocument();

    await user.type(screen.getByLabelText(/Indexer URL/), "https://tracker.test");
    await user.click(screen.getByRole("button", { name: "Test Connection" }));
    expect(onTest).toHaveBeenCalledWith(
      expect.objectContaining({
        base_url: "https://tracker.test",
        protocol: "torrent",
        use_custom_timeout: true,
        timeout_seconds: 15,
      }),
    );
    expect(screen.getByTestId("connection-test-result")).toHaveTextContent("Connection OK");
  });

  it("loads catalog, opens dynamic form for a discovered plugin, and tests an unsaved draft", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url === "/api/v1/plugins") {
        return new Response(
          JSON.stringify([
            {
              plugin_id: "sample-indexer",
              name: "Sample Reference Indexer",
              version: "0.1.0",
              api_version: 1,
              category: "indexers",
              source: "local",
              source_location: "/plugins/sample_indexer.py",
              load_status: "available",
              author: "Team",
              description: "Demo",
              capabilities: {},
              load_error: null,
            },
          ]),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url === "/api/v1/plugins/instances") {
        return new Response(JSON.stringify([]), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "/api/v1/plugins/sample-indexer/schema") {
        return new Response(JSON.stringify(SAMPLE_SCHEMA), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url === "/api/v1/plugins/sample-indexer/test" && init?.method === "POST") {
        return new Response(
          JSON.stringify({ ok: true, message: "Draft OK", details: {}, latency_ms: 10 }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    const bootstrap: BootstrapResponse = {
      instance_id: "test-inst",
      instance_name: "Test",
      instance_mode: "multi",
      auth_mode: "none",
      rbac_enabled: false,
      setup_required: false,
      oidc_enabled: false,
      local_admin_fallback_enabled: true,
      enabled_media_types: ["movies", "audiobooks"],
      workspaces: [],
      principal: {
        authenticated: true,
        user_id: null,
        username: "admin",
        auth_source: "anonymous",
        role: "admin",
        allowed_media_types: ["movies", "audiobooks"],
      },
    };

    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={queryClient}>
        <PluginsPage bootstrap={bootstrap} />
      </QueryClientProvider>,
    );

    await waitFor(() => {
      expect(screen.getByText("Sample Reference Indexer")).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: "Add Instance" }));
    await waitFor(() => {
      expect(screen.getByTestId("dynamic-form-sample-indexer")).toBeInTheDocument();
    });

    await user.type(screen.getByLabelText(/Indexer URL/), "https://indexer.local");
    await user.click(screen.getByRole("button", { name: "Test Connection" }));
    await waitFor(() => {
      expect(screen.getByTestId("connection-test-result")).toHaveTextContent("Draft OK");
    });
  });
});
