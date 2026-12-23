import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ImportPipelinePanel } from "../components/ImportPipelinePanel";
import { MediaCronIntegrationPanel } from "../components/MediaCronIntegrationPanel";

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("MediaCronIntegrationPanel & ImportPipelinePanel (Feature 014)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders workers, retries/falls back delegated jobs, and dismisses review items", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/integrations/media-cron/status")) {
        return new Response(
          JSON.stringify({
            enabled_media_types: ["movies", "books"],
            delegated_media_types: ["movies", "books"],
            workers: [
              {
                worker_id: "mc-nas-01",
                hostname: "nas-01",
                version: "0.5.0",
                mode: "cron",
                supported_media_types: ["movies", "books"],
                capabilities: ["native_transfer", "ebook_convert"],
                active_job_ids: ["job_active_7"],
                stale: false,
                last_seen_at: "2026-12-23T09:00:00Z",
              },
            ],
            queue_counts: { movies: { pending: 2, leased: 1, failed: 1, completed: 4 } },
            open_review_count: 1,
          }),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/integrations/media-cron/jobs?limit=")) {
        return new Response(
          JSON.stringify([
            {
              job_id: "job_fail_1",
              job_type: "import_download",
              media_type: "movies",
              tracked_download_id: "dl_1",
              media_item_id: "mov_1",
              title: "Dune: Part Two",
              status: "failed",
              attempt_count: 3,
              max_attempts: 3,
              worker_id: "mc-nas-01",
              lease_expires_at: null,
              next_retry_at: null,
              progress: {},
              failure_code: "transfer_failed",
              failure_message: "Mount offline",
              quarantine_path: null,
              created_at: "2026-12-23T08:00:00Z",
              updated_at: "2026-12-23T08:05:00Z",
              completed_at: "2026-12-23T08:05:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/integrations/media-cron/review-items") && method === "GET") {
        return new Response(
          JSON.stringify([
            {
              id: "extrev_1",
              review_item_id: "rev_corrupt_9",
              worker_id: "mc-nas-01",
              event_type: "corrupt_container",
              media_type_guess: "movies",
              source_path: "/downloads/bad.mkv",
              review_path: "/review/bad.mkv",
              reason: "Corrupt MKV header",
              detected_hints: {},
              status: "open",
              resolution_action: null,
              created_at: "2026-12-23T08:10:00Z",
              resolved_at: null,
            },
          ]),
          { status: 200 },
        );
      }
      if (url.endsWith("/jobs/job_fail_1/fallback-builtin") && method === "POST") {
        return new Response(
          JSON.stringify({
            ok: true,
            job_id: "job_fail_1",
            status: "fallback_builtin",
            message: "Executed built-in fallback (imported); skipped Media-Cron-only directives.",
            skipped_directives: ["validate_integrity"],
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/review-items/extrev_1/dismiss") && method === "POST") {
        return new Response(
          JSON.stringify({
            id: "extrev_1",
            review_item_id: "rev_corrupt_9",
            worker_id: "mc-nas-01",
            event_type: "corrupt_container",
            media_type_guess: "movies",
            source_path: "/downloads/bad.mkv",
            review_path: "/review/bad.mkv",
            reason: "Corrupt MKV header",
            detected_hints: {},
            status: "dismissed",
            resolution_action: "dismissed_by_admin",
            created_at: "2026-12-23T08:10:00Z",
            resolved_at: "2026-12-23T09:10:00Z",
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithQuery(<MediaCronIntegrationPanel />);

    await waitFor(() => {
      expect(screen.getAllByText("mc-nas-01").length).toBeGreaterThanOrEqual(1);
      expect(screen.getByText("native_transfer, ebook_convert")).toBeTruthy();
      expect(screen.getByTestId("media-cron-queue-counts").textContent).toContain("pending: 2");
      expect(screen.getByText("Dune: Part Two")).toBeTruthy();
      expect(screen.getByText("rev_corrupt_9")).toBeTruthy();
    });

    fireEvent.click(screen.getByRole("button", { name: "Fallback to Built-In" }));
    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toContain("Executed built-in fallback");
    });

    fireEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    await waitFor(() => {
      expect(screen.getByRole("status").textContent).toContain("rev_corrupt_9");
    });
  });

  it("shows Books-only Media-Cron options when execution_mode is switched to media_cron", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/books/import-settings")) {
        return new Response(
          JSON.stringify({
            media_type: "books",
            root_folder: "/library/books",
            use_hardlinks: true,
            min_free_space_mb: 500,
            recycle_bin_path: "",
            recycle_bin_cleanup_days: 0,
            file_permissions: "",
            folder_permissions: "",
            allowed_extensions: [".epub"],
            ignore_samples: true,
            execution_mode: "builtin",
          }),
          { status: 200 },
        );
      }
      if (url.endsWith("/api/v1/books/naming")) {
        return new Response(
          JSON.stringify({
            media_type: "books",
            rename_enabled: true,
            replace_illegal_characters: true,
            colon_replacement: "space_dash",
            folder_format: "{Author}/{Title}",
            file_format: "{Title}",
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    renderWithQuery(<ImportPipelinePanel mediaType="books" displayName="Books" isAdmin={true} />);

    await waitFor(() => {
      expect(screen.getByLabelText("Import Execution Engine")).toBeTruthy();
      expect(screen.getByText(/Auto-Add Untracked Ad-Hoc/i)).toBeTruthy();
    });

    fireEvent.change(screen.getByLabelText("Import Execution Engine"), {
      target: { value: "media_cron" },
    });

    await waitFor(() => {
      expect(screen.getByTestId("media-cron-options-books")).toBeTruthy();
      expect(screen.getByText(/Convert E-Books to EPUB/i)).toBeTruthy();
      expect(screen.getByLabelText("Auto-Fallback Timeout Seconds")).toBeTruthy();
      expect(screen.getByText(/Relocate Seeding Torrents After Import/i)).toBeTruthy();
    });

    fireEvent.click(screen.getByText(/Relocate Seeding Torrents After Import/i));
    await waitFor(() => {
      expect(screen.getByLabelText("Relocate Seed Target Path")).toBeTruthy();
    });
  });
});
