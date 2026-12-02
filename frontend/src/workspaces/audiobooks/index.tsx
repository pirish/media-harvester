import { useCallback, useEffect, useState } from "react";
import { apiClient, type QualityProfile } from "../../api/client";
import type { WorkspaceProps } from "../registry";
import { AddAudiobookView } from "./AddAudiobookView";
import {
  audiobooksApi,
  type AudiobookAuthorSummary,
  type AudiobooksRootFolder,
  type AudiobookSummary,
} from "./api";
import { AudiobookDetailView } from "./AudiobookDetailView";
import { AudiobooksLibraryView } from "./AudiobooksLibraryView";
import { AudiobooksQueueView } from "./AudiobooksQueueView";
import { AudiobooksSettingsView } from "./AudiobooksSettingsView";
import { AuthorDetailView } from "./AuthorDetailView";
import { CalendarView } from "./CalendarView";
import { LibraryImportView } from "./LibraryImportView";
import { SeriesView } from "./SeriesView";
import { WantedView } from "./WantedView";

type AudiobooksTab =
  | "library"
  | "series"
  | "add"
  | "wanted"
  | "calendar"
  | "import"
  | "activity"
  | "settings";

export default function AudiobooksWorkspace({ workspace, isAdmin = true }: WorkspaceProps) {
  const [activeTab, setActiveTab] = useState<AudiobooksTab>("library");
  const [selectedBookId, setSelectedBookId] = useState<string | null>(null);
  const [selectedAuthorId, setSelectedAuthorId] = useState<string | null>(null);
  const [books, setBooks] = useState<AudiobookSummary[]>([]);
  const [authors, setAuthors] = useState<AudiobookAuthorSummary[]>([]);
  const [profiles, setProfiles] = useState<QualityProfile[]>([]);
  const [rootFolders, setRootFolders] = useState<AudiobooksRootFolder[]>([]);

  const reloadCoreData = useCallback(async () => {
    try {
      const [lib, auths, profs, roots] = await Promise.all([
        audiobooksApi.listLibrary().catch(() => []),
        audiobooksApi.listAuthors().catch(() => []),
        apiClient.fetchQualityProfiles("audiobooks").catch(() => []),
        audiobooksApi.listRootFolders().catch(() => []),
      ]);
      setBooks(Array.isArray(lib) ? lib : []);
      setAuthors(Array.isArray(auths) ? auths : []);
      setProfiles(Array.isArray(profs) ? profs : []);
      setRootFolders(Array.isArray(roots) ? roots : []);
    } catch {
      setBooks([]);
      setAuthors([]);
      setProfiles([]);
      setRootFolders([]);
    }
  }, []);

  useEffect(() => {
    void reloadCoreData();
  }, [reloadCoreData]);

  const accent = workspace.accent_color || "#8b5cf6";

  const openBook = (id: string) => {
    setSelectedAuthorId(null);
    setSelectedBookId(id);
    setActiveTab("library");
  };

  const openAuthor = (id: string) => {
    setSelectedBookId(null);
    setSelectedAuthorId(id);
    setActiveTab("library");
  };

  const navItems: Array<{ key: AudiobooksTab; label: string }> = [
    { key: "library", label: `Library (${books.length})` },
    { key: "series", label: "Series" },
    { key: "add", label: "Add Audiobook" },
    { key: "wanted", label: "Wanted" },
    { key: "calendar", label: "Calendar" },
    { key: "import", label: "Library Import" },
    { key: "activity", label: "Queue & Activity" },
    { key: "settings", label: "Audiobooks Settings" },
  ];

  return (
    <div
      className="audiobooks-workspace"
      data-testid="workspace-audiobooks"
      style={{ borderTop: `4px solid ${accent}`, paddingTop: "1rem" }}
    >
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "baseline",
          flexWrap: "wrap",
          gap: "0.75rem",
          marginBottom: "1rem",
        }}
      >
        <div>
          <h2 style={{ margin: 0, color: accent }}>{workspace.display_name}</h2>
          <small style={{ opacity: 0.8 }}>
            Author → Series → Audiobook (Narrator / Edition) · M4B & Multi-File Audio Organization
          </small>
        </div>
        <nav
          aria-label="Audiobooks Workspace Navigation"
          style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}
        >
          {navItems.map((item) => (
            <button
              key={item.key}
              type="button"
              aria-current={
                activeTab === item.key && !selectedBookId && !selectedAuthorId ? "page" : undefined
              }
              onClick={() => {
                setSelectedBookId(null);
                setSelectedAuthorId(null);
                setActiveTab(item.key);
              }}
              style={{
                borderBottom:
                  activeTab === item.key ? `2px solid ${accent}` : "2px solid transparent",
                fontWeight: activeTab === item.key ? 700 : 400,
              }}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </header>

      {selectedBookId ? (
        <AudiobookDetailView
          audiobookId={selectedBookId}
          onBack={() => setSelectedBookId(null)}
          onOpenAuthor={openAuthor}
          onDeleted={async () => {
            setSelectedBookId(null);
            await reloadCoreData();
          }}
        />
      ) : selectedAuthorId ? (
        <AuthorDetailView
          authorId={selectedAuthorId}
          onBack={() => setSelectedAuthorId(null)}
          onOpenBook={openBook}
          onChanged={reloadCoreData}
        />
      ) : activeTab === "library" ? (
        <AudiobooksLibraryView
          books={books}
          authors={authors}
          profiles={profiles}
          rootFolders={rootFolders}
          onOpenBook={openBook}
          onOpenAuthor={openAuthor}
          onChanged={reloadCoreData}
        />
      ) : activeTab === "series" ? (
        <SeriesView onOpenBook={openBook} onOpenAuthor={openAuthor} />
      ) : activeTab === "add" ? (
        <AddAudiobookView
          profiles={profiles}
          rootFolders={rootFolders}
          onAdded={reloadCoreData}
          onOpenBook={openBook}
        />
      ) : activeTab === "wanted" ? (
        <WantedView onOpenBook={openBook} />
      ) : activeTab === "calendar" ? (
        <CalendarView onOpenBook={openBook} />
      ) : activeTab === "import" ? (
        <LibraryImportView
          rootFolders={rootFolders}
          profiles={profiles}
          onCommitted={reloadCoreData}
        />
      ) : activeTab === "activity" ? (
        <AudiobooksQueueView books={books} onImported={reloadCoreData} />
      ) : (
        <AudiobooksSettingsView
          isAdmin={isAdmin}
          rootFolders={rootFolders}
          profiles={profiles}
          onChanged={reloadCoreData}
        />
      )}
    </div>
  );
}
