import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";
import { App } from "./App";
import type { BootstrapResponse } from "./api/client";

function renderApp(bootstrap: BootstrapResponse, initialPath = "/") {
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/api/v1/system/bootstrap")) {
      return new Response(JSON.stringify(bootstrap), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    if (url.includes("/api/v1/settings/")) {
      return new Response(JSON.stringify([]), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    }
    return new Response(JSON.stringify({}), { status: 200 });
  });
  vi.stubGlobal("fetch", fetchMock);

  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });

  render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialPath]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  window.localStorage.clear();
});

describe("Media Harvester Modular SPA Shell", () => {
  it("boots directly into single audiobooks workspace with violet accent and no switcher", async () => {
    renderApp({
      instance_id: "audiobooks-prod",
      instance_name: "Audiobooks Harvester",
      instance_mode: "single",
      auth_mode: "none",
      rbac_enabled: false,
      setup_required: false,
      oidc_enabled: false,
      local_admin_fallback_enabled: true,
      enabled_media_types: ["audiobooks"],
      workspaces: [
        {
          media_type: "audiobooks",
          display_name: "Audiobooks",
          icon: "headphones",
          accent_color: "#8b5cf6",
          accent_name: "violet",
          route_prefix: "/api/v1/audiobooks",
          settings_scope: "media:audiobooks",
          workspace_path: "/audiobooks",
        },
      ],
      principal: {
        authenticated: true,
        user_id: null,
        username: "anonymous",
        auth_source: "anonymous",
        role: "admin",
        allowed_media_types: ["audiobooks"],
      },
    });

    await waitFor(() => {
      expect(screen.getByTestId("workspace-audiobooks")).toBeInTheDocument();
    });
    expect(screen.queryByTestId("workspace-switcher")).not.toBeInTheDocument();
    expect(screen.queryByText("Movies")).not.toBeInTheDocument();
    expect(document.documentElement.style.getPropertyValue("--accent-primary")).toBe("#8b5cf6");
  });

  it("renders workspace switcher in multi mode and updates accent tokens while excluding disabled domains", async () => {
    const user = userEvent.setup();
    renderApp({
      instance_id: "homelab-multi",
      instance_name: "Homelab Harvester",
      instance_mode: "multi",
      auth_mode: "none",
      rbac_enabled: false,
      setup_required: false,
      oidc_enabled: false,
      local_admin_fallback_enabled: true,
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
        {
          media_type: "audiobooks",
          display_name: "Audiobooks",
          icon: "headphones",
          accent_color: "#8b5cf6",
          accent_name: "violet",
          route_prefix: "/api/v1/audiobooks",
          settings_scope: "media:audiobooks",
          workspace_path: "/audiobooks",
        },
      ],
      principal: {
        authenticated: true,
        user_id: null,
        username: "anonymous",
        auth_source: "anonymous",
        role: "admin",
        allowed_media_types: ["movies", "audiobooks"],
      },
    });

    await waitFor(() => {
      expect(screen.getByTestId("workspace-movies")).toBeInTheDocument();
    });
    expect(screen.getByTestId("workspace-switcher")).toBeInTheDocument();
    expect(screen.queryByText("TV Series")).not.toBeInTheDocument();
    expect(screen.queryByText("Music")).not.toBeInTheDocument();
    expect(screen.queryByText("Books")).not.toBeInTheDocument();
    expect(document.documentElement.style.getPropertyValue("--accent-primary")).toBe("#f59e0b");

    const switchStart = performance.now();
    await user.click(screen.getByRole("link", { name: "Audiobooks" }));
    await waitFor(() => {
      expect(screen.getByTestId("workspace-audiobooks")).toBeInTheDocument();
    });
    expect(performance.now() - switchStart).toBeLessThan(500);
    expect(document.documentElement.style.getPropertyValue("--accent-primary")).toBe("#8b5cf6");
  });

  it("shows NoAccessPage when RBAC user has zero permitted enabled workspaces", async () => {
    renderApp({
      instance_id: "audiobooks-only",
      instance_name: "Audiobooks Harvester",
      instance_mode: "single",
      auth_mode: "forms",
      rbac_enabled: true,
      setup_required: false,
      oidc_enabled: false,
      local_admin_fallback_enabled: true,
      enabled_media_types: ["audiobooks"],
      workspaces: [],
      principal: {
        authenticated: true,
        user_id: "u-movies",
        username: "movies-only",
        auth_source: "local",
        role: "curator",
        allowed_media_types: [],
      },
    });

    await waitFor(() => {
      expect(screen.getByTestId("no-access-page")).toBeInTheDocument();
    });
  });
});
