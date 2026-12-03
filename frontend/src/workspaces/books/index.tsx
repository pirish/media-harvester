import { useCallback, useEffect, useState } from "react";
import { apiClient, type QualityProfile } from "../../api/client";
import type { WorkspaceProps } from "../registry";
import { AddBookView } from "./AddBookView";
import {
  booksApi,
  type AuthorSummary,
  type BookMetadataProfile,
  type BookRootFolder,
} from "./api";
import { AuthorDetailView } from "./AuthorDetailView";
import { AuthorLibraryView } from "./AuthorLibraryView";
import { BookDetailView } from "./BookDetailView";
import { BookShelfView } from "./BookShelfView";
import { BooksQueueView } from "./BooksQueueView";
import { BooksSettingsView } from "./BooksSettingsView";
import { CalendarView } from "./CalendarView";
import { LibraryImportView } from "./LibraryImportView";
import { WantedView } from "./WantedView";

type BooksTab =
  | "authors"
  | "shelf"
  | "add"
  | "calendar"
  | "wanted"
  | "import"
  | "activity"
  | "settings";

export default function BooksWorkspace({ workspace, isAdmin = true }: WorkspaceProps) {
  const [activeTab, setActiveTab] = useState<BooksTab>("authors");
  const [selectedAuthorId, setSelectedAuthorId] = useState<string | null>(null);
  const [selectedBookId, setSelectedBookId] = useState<string | null>(null);
  const [authors, setAuthors] = useState<AuthorSummary[]>([]);
  const [qualityProfiles, setQualityProfiles] = useState<QualityProfile[]>([]);
  const [metadataProfiles, setMetadataProfiles] = useState<BookMetadataProfile[]>([]);
  const [rootFolders, setRootFolders] = useState<BookRootFolder[]>([]);

  const reloadCoreData = useCallback(async () => {
    try {
      const [authorList, qProfs, mProfs, roots] = await Promise.all([
        booksApi.listAuthors().catch(() => []),
        apiClient.fetchQualityProfiles("books").catch(() => []),
        booksApi.listMetadataProfiles().catch(() => []),
        booksApi.listRootFolders().catch(() => []),
      ]);
      setAuthors(Array.isArray(authorList) ? authorList : []);
      setQualityProfiles(Array.isArray(qProfs) ? qProfs : []);
      setMetadataProfiles(Array.isArray(mProfs) ? mProfs : []);
      setRootFolders(Array.isArray(roots) ? roots : []);
    } catch {
      setAuthors([]);
      setQualityProfiles([]);
      setMetadataProfiles([]);
      setRootFolders([]);
    }
  }, []);

  useEffect(() => {
    void reloadCoreData();
  }, [reloadCoreData]);

  const accent = workspace.accent_color || "#ea580c";

  const navItems: Array<{ key: BooksTab; label: string }> = [
    { key: "authors", label: `Authors (${authors.length})` },
    { key: "shelf", label: "Book Shelf" },
    { key: "add", label: "Add Book / ISBN" },
    { key: "calendar", label: "Calendar" },
    { key: "wanted", label: "Wanted" },
    { key: "import", label: "Library Import" },
    { key: "activity", label: "Queue & History" },
    { key: "settings", label: "Books Settings" },
  ];

  return (
    <div
      data-testid="workspace-books"
      style={{
        borderTop: `4px solid ${accent}`,
        padding: "1rem",
      }}
    >
      <header
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "0.75rem",
          marginBottom: "1rem",
        }}
      >
        <div>
          <h2 style={{ margin: 0, color: accent }}>Books</h2>
          <p style={{ margin: "0.15rem 0 0", fontSize: "0.85rem", opacity: 0.8 }}>
            Author → Series → Book → Edition Workspace (Strictly Read-Only eBook Validation, Zero
            Sidecars)
          </p>
        </div>
        <nav
          aria-label="Books Navigation"
          style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}
        >
          {navItems.map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => {
                setSelectedBookId(null);
                setSelectedAuthorId(null);
                setActiveTab(tab.key);
              }}
              aria-current={
                activeTab === tab.key && !selectedAuthorId && !selectedBookId ? "page" : undefined
              }
              style={{
                padding: "0.4rem 0.7rem",
                borderRadius: "6px",
                border: `1px solid ${activeTab === tab.key ? accent : "#334155"}`,
                background: activeTab === tab.key ? `${accent}22` : "transparent",
                color: "inherit",
                cursor: "pointer",
              }}
            >
              {tab.label}
            </button>
          ))}
        </nav>
      </header>

      {selectedBookId ? (
        <BookDetailView
          bookId={selectedBookId}
          onBack={() => {
            setSelectedBookId(null);
            void reloadCoreData();
          }}
        />
      ) : selectedAuthorId ? (
        <AuthorDetailView
          authorId={selectedAuthorId}
          onBack={() => {
            setSelectedAuthorId(null);
            void reloadCoreData();
          }}
          onSelectBook={(bid) => setSelectedBookId(bid)}
        />
      ) : activeTab === "authors" ? (
        <AuthorLibraryView
          authors={authors}
          qualityProfiles={qualityProfiles}
          metadataProfiles={metadataProfiles}
          rootFolders={rootFolders}
          onSelectAuthor={(aid) => setSelectedAuthorId(aid)}
          onRefresh={() => void reloadCoreData()}
        />
      ) : activeTab === "shelf" ? (
        <BookShelfView onSelectBook={(bid) => setSelectedBookId(bid)} />
      ) : activeTab === "add" ? (
        <AddBookView
          qualityProfiles={qualityProfiles}
          metadataProfiles={metadataProfiles}
          rootFolders={rootFolders}
          onAdded={(aid) => {
            void reloadCoreData();
            setSelectedAuthorId(aid);
          }}
        />
      ) : activeTab === "calendar" ? (
        <CalendarView />
      ) : activeTab === "wanted" ? (
        <WantedView />
      ) : activeTab === "import" ? (
        <LibraryImportView
          rootFolders={rootFolders}
          qualityProfiles={qualityProfiles}
          metadataProfiles={metadataProfiles}
          onImported={() => void reloadCoreData()}
        />
      ) : activeTab === "activity" ? (
        <BooksQueueView />
      ) : (
        <BooksSettingsView
          isAdmin={isAdmin}
          rootFolders={rootFolders}
          metadataProfiles={metadataProfiles}
          onChanged={() => void reloadCoreData()}
        />
      )}
    </div>
  );
}
