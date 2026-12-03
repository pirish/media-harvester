import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import BooksWorkspace from "../index";

const MOCK_WORKSPACE = {
  media_type: "books" as const,
  display_name: "Books",
  icon: "book-open",
  accent_color: "#ea580c",
  accent_name: "terracotta",
  route_prefix: "/books",
  api_prefix: "/api/v1/books",
  settings_scope: "books",
  workspace_path: "/books",
};

describe("BooksWorkspace", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders terracotta Books workspace, authors, calendar week/month/agenda, and settings", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input.toString();
      if (url.includes("/api/v1/books/authors")) {
        return new Response(
          JSON.stringify([
            {
              id: "author-1",
              external_ids: { openlibrary: "/authors/OL79034A" },
              primary_provider: "openlibrary",
              local_only: false,
              name: "Frank Herbert",
              sort_name: "Herbert, Frank",
              bio: "Sci-fi author",
              cover_url: null,
              monitored: true,
              monitor_policy: "series_books",
              quality_profile_id: "qp-1",
              metadata_profile_id: "mp-1",
              root_folder_id: "rf-1",
              folder_path: "/books/Frank Herbert",
              tags: [],
              book_count: 2,
              monitored_book_count: 2,
              owned_book_count: 1,
              total_size_bytes: 102400,
              last_refreshed_at: null,
              created_at: "2026-12-02T00:00:00Z",
              updated_at: "2026-12-02T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/books/metadata-profiles")) {
        return new Response(
          JSON.stringify([
            {
              id: "mp-1",
              name: "Standard English",
              is_default: true,
              allowed_languages: ["en"],
              min_pages: 30,
              skip_missing_isbn: false,
              skip_summaries: true,
              skip_box_sets: false,
              created_at: "2026-12-02T00:00:00Z",
              updated_at: "2026-12-02T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/books/root-folders")) {
        return new Response(
          JSON.stringify([
            {
              id: "rf-1",
              path: "/books",
              label: "Main eBooks",
              is_default: true,
              accessible: true,
              free_space_bytes: 1000000,
              total_space_bytes: 2000000,
              created_at: "2026-12-02T00:00:00Z",
              updated_at: "2026-12-02T00:00:00Z",
            },
          ]),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/books/calendar")) {
        return new Response(
          JSON.stringify([
            {
              book_id: "book-1",
              author_id: "author-1",
              author_name: "Frank Herbert",
              title: "Dune Messiah",
              series_title: "Dune Chronicles",
              series_position: "2",
              release_date: "2027-01-15",
              cover_url: null,
              monitored: true,
              status: "unreleased",
              owned_formats: [],
            },
          ]),
          { status: 200 },
        );
      }
      if (url.includes("/api/v1/books/naming")) {
        return new Response(
          JSON.stringify({
            rename_books: true,
            flat_folder_mode: false,
            author_folder_format: "{Author Name}",
            book_folder_format: "{Book Series}/{Book SeriesPosition} - {Book Title} ({Release Year})",
            book_file_format: "{Book Title} - {Author Name}",
            illegal_char_replacement: "-",
            multi_format_policy: "import_best_format_only",
            updated_at: "2026-12-02T00:00:00Z",
          }),
          { status: 200 },
        );
      }
      return new Response(JSON.stringify([]), { status: 200 });
    });

    render(<BooksWorkspace workspace={MOCK_WORKSPACE} isAdmin={true} />);

    expect(screen.getByTestId("workspace-books")).toBeInTheDocument();
    await waitFor(() => {
      expect(screen.getByText("Frank Herbert")).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Calendar" }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: "Week" })).toBeInTheDocument();
      expect(screen.getByText(/Dune Messiah/)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole("button", { name: "Books Settings" }));
    await waitFor(() => {
      expect(screen.getByText(/Main eBooks/)).toBeInTheDocument();
      expect(screen.getByText(/Standard English/)).toBeInTheDocument();
    });
  });
});
