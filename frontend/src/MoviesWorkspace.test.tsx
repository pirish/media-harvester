import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { apiClient, type WorkspaceDescriptor } from "./api/client";
import MoviesWorkspace from "./workspaces/movies";

const MOVIES_WS: WorkspaceDescriptor = {
  media_type: "movies",
  display_name: "Movies",
  icon: "film",
  accent_color: "#f59e0b",
  accent_name: "amber",
  route_prefix: "/api/v1/movies",
  settings_scope: "media:movies",
  workspace_path: "/movies",
};

function renderWithQuery(ui: React.ReactElement) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}>{ui}</QueryClientProvider>);
}

describe("MoviesWorkspace (Feature 006)", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders Movies Library, Bulk Edit, Add Movie search, Collections, Wanted, Calendar, and Settings", async () => {
    vi.spyOn(apiClient, "fetchMoviesLibrary").mockResolvedValue([
      {
        movie_id: "m-1",
        tmdb_id: 603,
        imdb_id: "tt0133093",
        title: "The Matrix",
        sort_title: "matrix",
        year: 1999,
        runtime_minutes: 136,
        certification: "R",
        genres: ["Sci-Fi"],
        status: "missing",
        minimum_availability: "released",
        is_available: true,
        cutoff_unmet: false,
        monitored: true,
        quality_profile_id: "qp-1",
        root_folder_id: "rf-1",
        folder_path: "/media/movies/The Matrix (1999)",
        collection_id: "col-1",
        poster_url: null,
        backdrop_url: null,
        has_file: false,
        size_bytes: 0,
        file_quality_title: null,
        in_cinemas_at: "1999-03-31",
        digital_release_at: null,
        physical_release_at: "1999-09-21",
        tags: [],
        added_at: "2026-06-01T00:00:00Z",
      },
    ]);
    vi.spyOn(apiClient, "fetchQualityProfiles").mockResolvedValue([
      {
        profile_id: "qp-1",
        media_type: "movies",
        name: "HD-720p/1080p",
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
    ]);
    vi.spyOn(apiClient, "fetchMoviesRootFolders").mockResolvedValue([
      {
        root_folder_id: "rf-1",
        path: "/media/movies",
        label: "Primary Movies",
        is_default: true,
        accessible: true,
        free_space_bytes: 500_000_000_000,
        total_space_bytes: 1_000_000_000_000,
        movie_count: 1,
      },
    ]);
    const bulkSpy = vi.spyOn(apiClient, "bulkEditMovies").mockResolvedValue({
      affected_count: 1,
      movie_ids: ["m-1"],
      warnings: [],
    });
    vi.spyOn(apiClient, "lookupMovies").mockResolvedValue([
      {
        tmdb_id: 27205,
        imdb_id: "tt1375666",
        title: "Inception",
        original_title: "Inception",
        year: 2010,
        overview: "Dream heist.",
        runtime_minutes: 148,
        poster_url: null,
        backdrop_url: null,
        vote_average: 8.4,
        in_library: false,
        existing_movie_id: null,
      },
    ]);
    vi.spyOn(apiClient, "fetchMovieCollections").mockResolvedValue([
      {
        collection_id: "col-1",
        tmdb_collection_id: 2344,
        title: "The Matrix Collection",
        overview: "Trilogy",
        poster_url: null,
        backdrop_url: null,
        monitored: false,
        search_on_add: false,
        quality_profile_id: "qp-1",
        root_folder_id: "rf-1",
        minimum_availability: "released",
        owned_count: 1,
        missing_count: 2,
        parts: [
          {
            tmdb_id: 603,
            title: "The Matrix",
            year: 1999,
            overview: "",
            poster_url: null,
            in_library: true,
            movie_id: "m-1",
            status: "missing",
            excluded: false,
          },
        ],
      },
    ]);
    vi.spyOn(apiClient, "fetchMoviesCalendar").mockResolvedValue([
      {
        movie_id: "m-1",
        tmdb_id: 603,
        title: "The Matrix",
        year: 1999,
        milestone: "digital",
        date: "2026-07-01",
        status: "missing",
        monitored: true,
        has_file: false,
        poster_url: null,
      },
    ]);
    vi.spyOn(apiClient, "fetchWantedMissingMovies").mockResolvedValue([]);

    renderWithQuery(<MoviesWorkspace workspace={MOVIES_WS} isAdmin={true} />);

    // Library renders The Matrix
    expect(await screen.findByText(/The Matrix \(1999\)/)).toBeTruthy();

    // Select & Bulk Edit
    fireEvent.click(screen.getByLabelText("Select The Matrix"));
    fireEvent.click(screen.getByText("Bulk Edit (1)"));
    fireEvent.click(screen.getByText("Apply Bulk Edit"));
    await waitFor(() => expect(bulkSpy).toHaveBeenCalledTimes(1));

    // Add Movie TMDB lookup
    fireEvent.click(screen.getByText("Add Movie"));
    fireEvent.change(screen.getByLabelText("Search TMDB or IMDB"), {
      target: { value: "Inception" },
    });
    fireEvent.click(screen.getByText("Search TMDB"));
    expect(await screen.findByText(/Inception \(2010\)/)).toBeTruthy();

    // Collections tab
    fireEvent.click(screen.getByText("Collections"));
    expect(await screen.findByText("The Matrix Collection")).toBeTruthy();

    // Calendar tab + .ics link
    fireEvent.click(screen.getByText("Calendar"));
    expect(await screen.findByText(/Subscribe \/ Download iCal/)).toBeTruthy();
  });

  it("opens Movie Detail with Interactive Search approved & Force Manual Grab controls", async () => {
    vi.spyOn(apiClient, "fetchMoviesLibrary").mockResolvedValue([
      {
        movie_id: "m-1",
        tmdb_id: 603,
        imdb_id: "tt0133093",
        title: "The Matrix",
        sort_title: "matrix",
        year: 1999,
        runtime_minutes: 136,
        certification: "R",
        genres: ["Sci-Fi"],
        status: "missing",
        minimum_availability: "released",
        is_available: true,
        cutoff_unmet: false,
        monitored: true,
        quality_profile_id: "qp-1",
        root_folder_id: "rf-1",
        folder_path: "/media/movies/The Matrix (1999)",
        collection_id: null,
        poster_url: null,
        backdrop_url: null,
        has_file: false,
        size_bytes: 0,
        file_quality_title: null,
        in_cinemas_at: null,
        digital_release_at: null,
        physical_release_at: null,
        tags: [],
        added_at: "2026-06-01T00:00:00Z",
      },
    ]);
    vi.spyOn(apiClient, "fetchQualityProfiles").mockResolvedValue([]);
    vi.spyOn(apiClient, "fetchMoviesRootFolders").mockResolvedValue([]);
    vi.spyOn(apiClient, "fetchMovieDetail").mockResolvedValue({
      movie_id: "m-1",
      tmdb_id: 603,
      imdb_id: "tt0133093",
      title: "The Matrix",
      sort_title: "matrix",
      original_title: "The Matrix",
      alternate_titles: [],
      year: 1999,
      overview: "Welcome to the real world.",
      runtime_minutes: 136,
      certification: "R",
      genres: ["Sci-Fi"],
      ratings: {},
      tmdb_status: "Released",
      status: "missing",
      minimum_availability: "released",
      is_available: true,
      cutoff_unmet: false,
      monitored: true,
      quality_profile_id: "qp-1",
      root_folder_id: "rf-1",
      folder_path: "/media/movies/The Matrix (1999)",
      collection_id: null,
      collection_title: null,
      poster_url: null,
      backdrop_url: null,
      has_file: false,
      size_bytes: 0,
      file_quality_title: null,
      movie_file: null,
      in_cinemas_at: null,
      digital_release_at: null,
      physical_release_at: null,
      tags: [],
      last_refreshed_at: null,
      added_at: "2026-06-01T00:00:00Z",
    });
    vi.spyOn(apiClient, "interactiveSearchMovie").mockResolvedValue({
      movie_id: "m-1",
      title: "The Matrix",
      year: 1999,
      imdb_id: "tt0133093",
      tmdb_id: 603,
      total_results: 2,
      results: [
        {
          title: "The.Matrix.1999.1080p.BluRay.x264-GRP",
          indexer_id: "idx-1",
          protocol: "torrent",
          seeders: 50,
          decision: {
            approved: true,
            quality_id: "bluray_1080p",
            quality_title: "Bluray-1080p",
            is_proper: false,
            is_repack: false,
            matched_custom_formats: [],
            custom_format_score: 10,
            release_profile_score: 0,
            total_score: 10,
            rejections: [],
          },
        },
        {
          title: "The.Matrix.1999.CAM.x264-BAD",
          indexer_id: "idx-1",
          protocol: "torrent",
          seeders: 2,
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
            rejections: [{ code: "QUALITY_DISALLOWED", message: "CAM is not allowed", severity: "permanent" }],
          },
        },
      ],
      indexer_errors: [],
    });

    renderWithQuery(<MoviesWorkspace workspace={MOVIES_WS} isAdmin={true} />);
    fireEvent.click(await screen.findByText(/The Matrix \(1999\)/));
    expect(await screen.findByText("Welcome to the real world.")).toBeTruthy();

    fireEvent.click(screen.getAllByText("Interactive Search")[0]);
    expect(await screen.findByText("The.Matrix.1999.1080p.BluRay.x264-GRP")).toBeTruthy();
    expect(screen.getByText("Grab")).toBeTruthy();
    expect(screen.getByText("Force Manual Grab")).toBeTruthy();
  });
});
