import { useCallback, useEffect, useState } from "react";
import { apiClient, type QualityProfile } from "../../api/client";
import type { WorkspaceProps } from "../registry";
import { AddArtistView } from "./AddArtistView";
import {
  musicApi,
  type MusicArtistSummary,
  type MusicMetadataProfile,
  type MusicRootFolder,
} from "./api";
import { ArtistDetailView } from "./ArtistDetailView";
import { ArtistLibraryView } from "./ArtistLibraryView";
import { CalendarView } from "./CalendarView";
import { LibraryImportView } from "./LibraryImportView";
import { MusicQueueView } from "./MusicQueueView";
import { MusicSettingsView } from "./MusicSettingsView";
import { WantedView } from "./WantedView";

type MusicTab = "library" | "add" | "calendar" | "wanted" | "import" | "activity" | "settings";

export default function MusicWorkspace({ workspace, isAdmin = true }: WorkspaceProps) {
  const [activeTab, setActiveTab] = useState<MusicTab>("library");
  const [selectedArtistId, setSelectedArtistId] = useState<string | null>(null);
  const [artists, setArtists] = useState<MusicArtistSummary[]>([]);
  const [qualityProfiles, setQualityProfiles] = useState<QualityProfile[]>([]);
  const [metadataProfiles, setMetadataProfiles] = useState<MusicMetadataProfile[]>([]);
  const [rootFolders, setRootFolders] = useState<MusicRootFolder[]>([]);

  const reloadCoreData = useCallback(async () => {
    try {
      const [artistList, qProfs, mProfs, roots] = await Promise.all([
        musicApi.listArtists().catch(() => []),
        apiClient.fetchQualityProfiles("music").catch(() => []),
        musicApi.listMetadataProfiles().catch(() => []),
        musicApi.listRootFolders().catch(() => []),
      ]);
      setArtists(Array.isArray(artistList) ? artistList : []);
      setQualityProfiles(Array.isArray(qProfs) ? qProfs : []);
      setMetadataProfiles(Array.isArray(mProfs) ? mProfs : []);
      setRootFolders(Array.isArray(roots) ? roots : []);
    } catch {
      setArtists([]);
      setQualityProfiles([]);
      setMetadataProfiles([]);
      setRootFolders([]);
    }
  }, []);

  useEffect(() => {
    void reloadCoreData();
  }, [reloadCoreData]);

  const accent = workspace.accent_color || "#10b981";

  const navItems: Array<{ key: MusicTab; label: string }> = [
    { key: "library", label: `Artists (${artists.length})` },
    { key: "add", label: "Add Artist / Album" },
    { key: "calendar", label: "Calendar" },
    { key: "wanted", label: "Wanted" },
    { key: "import", label: "Library Import" },
    { key: "activity", label: "Queue & History" },
    { key: "settings", label: "Music Settings" },
  ];

  return (
    <div
      data-testid="workspace-music"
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
          <h2 style={{ margin: 0, color: accent }}>Music</h2>
          <p style={{ margin: "0.15rem 0 0", fontSize: "0.85rem", opacity: 0.8 }}>
            Artist → Album → Edition → Track Workspace (Strictly Read-Only Audio Probing, Zero Sidecars)
          </p>
        </div>
        <nav aria-label="Music Navigation" style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
          {navItems.map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => {
                setSelectedArtistId(null);
                setActiveTab(tab.key);
              }}
              aria-current={activeTab === tab.key && !selectedArtistId ? "page" : undefined}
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

      {selectedArtistId ? (
        <ArtistDetailView
          artistId={selectedArtistId}
          qualityProfiles={qualityProfiles}
          metadataProfiles={metadataProfiles}
          onBack={() => {
            setSelectedArtistId(null);
            void reloadCoreData();
          }}
          onDeleted={() => {
            setSelectedArtistId(null);
            void reloadCoreData();
          }}
        />
      ) : activeTab === "library" ? (
        <ArtistLibraryView
          artists={artists}
          qualityProfiles={qualityProfiles}
          metadataProfiles={metadataProfiles}
          rootFolders={rootFolders}
          onSelectArtist={(id) => setSelectedArtistId(id)}
          onRefresh={() => void reloadCoreData()}
        />
      ) : activeTab === "add" ? (
        <AddArtistView
          qualityProfiles={qualityProfiles}
          metadataProfiles={metadataProfiles}
          rootFolders={rootFolders}
          onAdded={(artistId) => {
            void reloadCoreData();
            setSelectedArtistId(artistId);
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
          onCommitted={() => {
            void reloadCoreData();
            setActiveTab("library");
          }}
        />
      ) : activeTab === "activity" ? (
        <MusicQueueView />
      ) : (
        <MusicSettingsView
          isAdmin={isAdmin}
          rootFolders={rootFolders}
          metadataProfiles={metadataProfiles}
          qualityProfiles={qualityProfiles}
          onReloadCore={() => void reloadCoreData()}
        />
      )}
    </div>
  );
}
