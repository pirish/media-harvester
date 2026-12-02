import { useCallback, useEffect, useState } from "react";
import { apiClient, type QualityProfile } from "../../api/client";
import type { WorkspaceProps } from "../registry";
import { AddSeriesView } from "./AddSeriesView";
import { tvApi, type SeriesSummary, type TvRootFolder } from "./api";
import { CalendarView } from "./CalendarView";
import { LibraryImportView } from "./LibraryImportView";
import { SeriesDetailView } from "./SeriesDetailView";
import { SeriesLibraryView } from "./SeriesLibraryView";
import { TvQueueView } from "./TvQueueView";
import { TvSettingsView } from "./TvSettingsView";
import { WantedView } from "./WantedView";

type TvTab = "library" | "add" | "calendar" | "wanted" | "import" | "activity" | "settings";

export default function TvWorkspace({ workspace, isAdmin = true }: WorkspaceProps) {
  const [activeTab, setActiveTab] = useState<TvTab>("library");
  const [selectedSeriesId, setSelectedSeriesId] = useState<string | null>(null);
  const [series, setSeries] = useState<SeriesSummary[]>([]);
  const [profiles, setProfiles] = useState<QualityProfile[]>([]);
  const [rootFolders, setRootFolders] = useState<TvRootFolder[]>([]);

  const reloadCoreData = useCallback(async () => {
    try {
      const [list, profs, roots] = await Promise.all([
        tvApi.listSeries().catch(() => []),
        apiClient.fetchQualityProfiles("tv").catch(() => []),
        tvApi.listRootFolders().catch(() => []),
      ]);
      setSeries(Array.isArray(list) ? list : []);
      setProfiles(Array.isArray(profs) ? profs : []);
      setRootFolders(Array.isArray(roots) ? roots : []);
    } catch {
      setSeries([]);
      setProfiles([]);
      setRootFolders([]);
    }
  }, []);

  useEffect(() => {
    void reloadCoreData();
  }, [reloadCoreData]);

  const accent = workspace.accent_color || "#06b6d4";

  const navItems: Array<{ key: TvTab; label: string }> = [
    { key: "library", label: `Series (${series.length})` },
    { key: "add", label: "Add Series" },
    { key: "calendar", label: "Calendar" },
    { key: "wanted", label: "Wanted" },
    { key: "import", label: "Library Import" },
    { key: "activity", label: "Queue & History" },
    { key: "settings", label: "TV Settings" },
  ];

  return (
    <div
      data-testid="workspace-tv"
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
          <h2 style={{ margin: 0, color: accent }}>TV Series</h2>
          <p style={{ margin: "0.15rem 0 0", fontSize: "0.85rem", opacity: 0.8 }}>
            Standard, Daily &amp; Anime Television Workspace (Zero-Sidecar Organization)
          </p>
        </div>
        <nav aria-label="TV Series Navigation" style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
          {navItems.map((item) => (
            <button
              key={item.key}
              type="button"
              onClick={() => {
                setSelectedSeriesId(null);
                setActiveTab(item.key);
              }}
              style={{
                border: activeTab === item.key ? `1px solid ${accent}` : "1px solid #334155",
                color: activeTab === item.key ? accent : undefined,
                fontWeight: activeTab === item.key ? 600 : 400,
              }}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </header>

      {selectedSeriesId ? (
        <SeriesDetailView
          seriesId={selectedSeriesId}
          onBack={() => setSelectedSeriesId(null)}
          onDeleted={async () => {
            setSelectedSeriesId(null);
            await reloadCoreData();
          }}
        />
      ) : activeTab === "library" ? (
        <SeriesLibraryView
          series={series}
          profiles={profiles}
          rootFolders={rootFolders}
          onSelectSeries={(id) => setSelectedSeriesId(id)}
          onChanged={reloadCoreData}
        />
      ) : activeTab === "add" ? (
        <AddSeriesView
          profiles={profiles}
          rootFolders={rootFolders}
          onAdded={async (id) => {
            await reloadCoreData();
            setSelectedSeriesId(id);
            setActiveTab("library");
          }}
        />
      ) : activeTab === "calendar" ? (
        <CalendarView />
      ) : activeTab === "wanted" ? (
        <WantedView />
      ) : activeTab === "import" ? (
        <LibraryImportView
          rootFolders={rootFolders}
          profiles={profiles}
          onImported={reloadCoreData}
        />
      ) : activeTab === "activity" ? (
        <TvQueueView series={series} onImported={reloadCoreData} />
      ) : (
        <TvSettingsView isAdmin={isAdmin} rootFolders={rootFolders} onChanged={reloadCoreData} />
      )}
    </div>
  );
}
