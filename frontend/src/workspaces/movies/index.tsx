import { useCallback, useEffect, useState } from "react";
import {
  apiClient,
  type MovieSummary,
  type MoviesRootFolder,
  type QualityProfile,
} from "../../api/client";
import { DownloadActivityPanel } from "../../components/DownloadActivityPanel";
import type { WorkspaceProps } from "../registry";
import { AddMovieView } from "./AddMovieView";
import { CalendarView } from "./CalendarView";
import { CollectionsView } from "./CollectionsView";
import { LibraryImportView } from "./LibraryImportView";
import { MovieDetailView } from "./MovieDetailView";
import { MoviesLibraryView } from "./MoviesLibraryView";
import { MoviesSettingsView } from "./MoviesSettingsView";
import { WantedView } from "./WantedView";

type MoviesTab =
  | "library"
  | "add"
  | "collections"
  | "wanted"
  | "calendar"
  | "import"
  | "activity"
  | "settings";

export default function MoviesWorkspace({ workspace, isAdmin = true }: WorkspaceProps) {
  const [activeTab, setActiveTab] = useState<MoviesTab>("library");
  const [selectedMovieId, setSelectedMovieId] = useState<string | null>(null);
  const [movies, setMovies] = useState<MovieSummary[]>([]);
  const [profiles, setProfiles] = useState<QualityProfile[]>([]);
  const [rootFolders, setRootFolders] = useState<MoviesRootFolder[]>([]);

  const reloadCoreData = useCallback(async () => {
    try {
      const [lib, profs, roots] = await Promise.all([
        apiClient.fetchMoviesLibrary().catch(() => []),
        apiClient.fetchQualityProfiles("movies").catch(() => []),
        apiClient.fetchMoviesRootFolders().catch(() => []),
      ]);
      setMovies(Array.isArray(lib) ? lib : []);
      setProfiles(Array.isArray(profs) ? profs : []);
      setRootFolders(Array.isArray(roots) ? roots : []);
    } catch {
      setMovies([]);
      setProfiles([]);
      setRootFolders([]);
    }
  }, []);

  useEffect(() => {
    void reloadCoreData();
  }, [reloadCoreData]);

  const openDetail = (movieId: string) => {
    setSelectedMovieId(movieId);
    setActiveTab("library");
  };

  const navItems: Array<{ key: MoviesTab; label: string }> = [
    { key: "library", label: `Library (${movies.length})` },
    { key: "add", label: "Add Movie" },
    { key: "collections", label: "Collections" },
    { key: "wanted", label: "Wanted" },
    { key: "calendar", label: "Calendar" },
    { key: "import", label: "Library Import" },
    { key: "activity", label: "Activity" },
    { key: "settings", label: "Movies Settings" },
  ];

  return (
    <div
      className="movies-workspace"
      data-testid="workspace-movies"
      style={{ borderTop: `4px solid ${workspace.accent_color || "#f59e0b"}`, paddingTop: "1rem" }}
    >
      <header style={{ display: "flex", justifyContent: "space-between", alignItems: "baseline", flexWrap: "wrap", gap: "0.75rem", marginBottom: "1rem" }}>
        <div>
          <h2 style={{ margin: 0, color: workspace.accent_color || "#f59e0b" }}>
            {workspace.display_name}
          </h2>
          <small style={{ opacity: 0.8 }}>
            Collection → Movie → Edition · Isolated Movies Library, Acquisition & Safe Organization
          </small>
        </div>
        <nav aria-label="Movies Workspace Navigation" style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
          {navItems.map((item) => (
            <button
              key={item.key}
              type="button"
              aria-current={activeTab === item.key && !selectedMovieId ? "page" : undefined}
              onClick={() => {
                setSelectedMovieId(null);
                setActiveTab(item.key);
              }}
              style={{
                borderBottom:
                  activeTab === item.key ? `2px solid ${workspace.accent_color || "#f59e0b"}` : "2px solid transparent",
                fontWeight: activeTab === item.key ? 700 : 400,
              }}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </header>

      {selectedMovieId ? (
        <MovieDetailView
          movieId={selectedMovieId}
          onBack={() => setSelectedMovieId(null)}
          onDeleted={async () => {
            setSelectedMovieId(null);
            await reloadCoreData();
          }}
        />
      ) : activeTab === "library" ? (
        <MoviesLibraryView
          movies={movies}
          profiles={profiles}
          rootFolders={rootFolders}
          onSelectMovie={openDetail}
          onRefresh={reloadCoreData}
          onNavigateAdd={() => setActiveTab("add")}
        />
      ) : activeTab === "add" ? (
        <AddMovieView
          profiles={profiles}
          rootFolders={rootFolders}
          onAdded={async (mid) => {
            await reloadCoreData();
            openDetail(mid);
          }}
        />
      ) : activeTab === "collections" ? (
        <CollectionsView onUpdated={reloadCoreData} />
      ) : activeTab === "wanted" ? (
        <WantedView onSelectMovie={openDetail} />
      ) : activeTab === "calendar" ? (
        <CalendarView onSelectMovie={openDetail} />
      ) : activeTab === "import" ? (
        <LibraryImportView
          rootFolders={rootFolders}
          profiles={profiles}
          onImported={reloadCoreData}
        />
      ) : activeTab === "activity" ? (
        <DownloadActivityPanel mediaType="movies" displayName="Movies" />
      ) : (
        <MoviesSettingsView
          isAdmin={isAdmin}
          rootFolders={rootFolders}
          onRootFoldersChanged={reloadCoreData}
        />
      )}
    </div>
  );
}
