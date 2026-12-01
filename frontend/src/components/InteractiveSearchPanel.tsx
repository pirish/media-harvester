import { type FormEvent, useState } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  apiClient,
  type MediaSearchRequest,
  type MediaSearchResponse,
  type MediaType,
  type ReleaseCandidate,
} from "../api/client";

interface InteractiveSearchPanelProps {
  mediaType: MediaType;
  displayName: string;
}

function formatBytes(bytes: number | null): string {
  if (bytes == null) return "—";
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB", "TB"];
  let value = bytes / 1024;
  let unitIdx = 0;
  while (value >= 1024 && unitIdx < units.length - 1) {
    value /= 1024;
    unitIdx += 1;
  }
  return `${value.toFixed(1)} ${units[unitIdx]}`;
}

function formatAge(ageHours: number | null): string {
  if (ageHours == null) return "—";
  if (ageHours < 48) return `${ageHours.toFixed(1)}h`;
  return `${(ageHours / 24).toFixed(0)}d`;
}

export function InteractiveSearchPanel({ mediaType, displayName }: InteractiveSearchPanelProps) {
  const queryClient = useQueryClient();
  const [queryText, setQueryText] = useState("");
  const [imdbId, setImdbId] = useState("");
  const [tmdbId, setTmdbId] = useState("");
  const [tvdbId, setTvdbId] = useState("");
  const [isbn, setIsbn] = useState("");
  const [season, setSeason] = useState("");
  const [episode, setEpisode] = useState("");
  const [author, setAuthor] = useState("");
  const [artist, setArtist] = useState("");
  const [album, setAlbum] = useState("");
  const [year, setYear] = useState("");
  const [bypassCache, setBypassCache] = useState(false);
  const [result, setResult] = useState<MediaSearchResponse | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [grabBanner, setGrabBanner] = useState<string | null>(null);
  const [grabbingKey, setGrabbingKey] = useState<string | null>(null);

  const searchMutation = useMutation({
    mutationFn: (payload: MediaSearchRequest) => apiClient.searchMediaReleases(mediaType, payload),
    onSuccess: (data) => {
      setErrorMsg(null);
      setResult(data);
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Search failed");
    },
  });

  const grabMutation = useMutation({
    mutationFn: ({
      candidate,
      force,
    }: {
      candidate: ReleaseCandidate;
      force: boolean;
    }) =>
      apiClient.grabMediaRelease(mediaType, {
        indexer_id: candidate.indexer_id,
        guid: candidate.guid,
        title: candidate.title,
        protocol: candidate.protocol,
        download_url: candidate.download_url,
        magnet_uri: candidate.magnet_uri,
        info_hash: candidate.info_hash,
        size_bytes: candidate.size_bytes,
        seed_ratio: candidate.seed_ratio,
        seed_time_minutes: candidate.seed_time_minutes,
        is_interactive: true,
        force_bypass_blocklist: force,
      }),
    onMutate: ({ candidate }) => {
      setGrabbingKey(`${candidate.indexer_id}-${candidate.guid}`);
      setGrabBanner(null);
      setErrorMsg(null);
    },
    onSuccess: (tracked) => {
      setGrabbingKey(null);
      setGrabBanner(
        `Grabbed "${tracked.release_title}" via ${tracked.client_name} (${tracked.status}).`,
      );
      void queryClient.invalidateQueries({ queryKey: ["queue", mediaType] });
      void queryClient.invalidateQueries({ queryKey: ["downloadHistory", mediaType] });
      void queryClient.invalidateQueries({ queryKey: ["mediaHistory", mediaType] });
    },
    onError: (err: unknown) => {
      setGrabbingKey(null);
      setErrorMsg(err instanceof Error ? `Grab failed: ${err.message}` : "Grab failed");
    },
  });

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    const externalIds: Record<string, string> = {};
    if (imdbId.trim()) externalIds.imdb = imdbId.trim();
    if (tmdbId.trim()) externalIds.tmdb = tmdbId.trim();
    if (tvdbId.trim()) externalIds.tvdb = tvdbId.trim();
    if (isbn.trim()) externalIds.isbn = isbn.trim();

    const payload: MediaSearchRequest = {
      mode: "interactive",
      query_text: queryText.trim(),
      external_ids: externalIds,
      season: season.trim() ? Number.parseInt(season, 10) : null,
      episode: episode.trim() ? Number.parseInt(episode, 10) : null,
      author: author.trim() || null,
      artist: artist.trim() || null,
      album: album.trim() || null,
      year: year.trim() ? Number.parseInt(year, 10) : null,
      bypass_cache: bypassCache,
    };
    searchMutation.mutate(payload);
  };

  return (
    <div className="card" data-testid={`interactive-search-${mediaType}`}>
      <h2>{displayName} Interactive Release Search</h2>
      <form onSubmit={handleSubmit} className="form-stack">
        <label className="form-stack">
          <span>Search Query</span>
          <input
            className="input"
            placeholder={`Search ${displayName.toLowerCase()} releases...`}
            value={queryText}
            onChange={(e) => setQueryText(e.target.value)}
          />
        </label>

        {mediaType === "movies" ? (
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
            <label className="form-stack">
              <span>IMDb ID</span>
              <input
                className="input"
                placeholder="tt0133093"
                value={imdbId}
                onChange={(e) => setImdbId(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>TMDB ID</span>
              <input
                className="input"
                placeholder="603"
                value={tmdbId}
                onChange={(e) => setTmdbId(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Year</span>
              <input
                type="number"
                className="input"
                placeholder="1999"
                value={year}
                onChange={(e) => setYear(e.target.value)}
              />
            </label>
          </div>
        ) : null}

        {mediaType === "tv" ? (
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
            <label className="form-stack">
              <span>TVDB ID</span>
              <input
                className="input"
                placeholder="393199"
                value={tvdbId}
                onChange={(e) => setTvdbId(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Season</span>
              <input
                type="number"
                min={0}
                className="input"
                value={season}
                onChange={(e) => setSeason(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Episode</span>
              <input
                type="number"
                min={0}
                className="input"
                value={episode}
                onChange={(e) => setEpisode(e.target.value)}
              />
            </label>
          </div>
        ) : null}

        {mediaType === "music" ? (
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
            <label className="form-stack">
              <span>Artist</span>
              <input
                className="input"
                placeholder="Daft Punk"
                value={artist}
                onChange={(e) => setArtist(e.target.value)}
              />
            </label>
            <label className="form-stack">
              <span>Album</span>
              <input
                className="input"
                placeholder="Discovery"
                value={album}
                onChange={(e) => setAlbum(e.target.value)}
              />
            </label>
          </div>
        ) : null}

        {mediaType === "books" || mediaType === "audiobooks" ? (
          <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
            <label className="form-stack">
              <span>Author</span>
              <input
                className="input"
                placeholder="Andy Weir"
                value={author}
                onChange={(e) => setAuthor(e.target.value)}
              />
            </label>
            {mediaType === "books" ? (
              <label className="form-stack">
                <span>ISBN</span>
                <input
                  className="input"
                  placeholder="9780593135204"
                  value={isbn}
                  onChange={(e) => setIsbn(e.target.value)}
                />
              </label>
            ) : null}
          </div>
        ) : null}

        <div style={{ display: "flex", gap: "1rem", alignItems: "center", flexWrap: "wrap" }}>
          <label style={{ display: "flex", gap: "0.4rem", alignItems: "center" }}>
            <input
              type="checkbox"
              checked={bypassCache}
              onChange={(e) => setBypassCache(e.target.checked)}
            />
            <span>Bypass cache</span>
          </label>
          <button type="submit" className="btn" disabled={searchMutation.isPending}>
            {searchMutation.isPending ? "Searching..." : `Search ${displayName}`}
          </button>
        </div>
      </form>

      {grabBanner ? (
        <p role="status" data-testid="grab-status-banner" style={{ marginTop: "0.75rem" }}>
          {grabBanner}
        </p>
      ) : null}

      {errorMsg ? (
        <p role="alert" style={{ marginTop: "0.75rem" }}>
          {errorMsg}
        </p>
      ) : null}

      {result ? (
        <div style={{ marginTop: "1rem" }} data-testid={`search-results-${mediaType}`}>
          <p>
            Found <strong>{result.candidates.length}</strong> candidates across{" "}
            {result.indexers_succeeded}/{result.indexers_queried} indexers ({result.elapsed_ms} ms
            {result.cache_hits > 0 ? `, ${result.cache_hits} cached` : ""}).
          </p>

          {result.notice ? <p role="status">{result.notice}</p> : null}

          {result.warnings.length > 0 ? (
            <div role="alert" data-testid="search-warnings">
              {result.warnings.map((w) => (
                <div key={`${w.indexer_id}-${w.code}`} className="badge badge-warning">
                  {w.indexer_name}: {w.message} ({w.code})
                </div>
              ))}
            </div>
          ) : null}

          {result.candidates.length > 0 ? (
            <table style={{ marginTop: "0.75rem" }}>
              <thead>
                <tr>
                  <th>Protocol</th>
                  <th>Title</th>
                  <th>Indexer</th>
                  <th>Size</th>
                  <th>Age</th>
                  <th>Swarm / Grabs</th>
                  <th>Decision / Score</th>
                  <th>Flags</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {result.candidates.map((cand) => {
                  const rowKey = `${cand.indexer_id}-${cand.guid}`;
                  const isGrabbing = grabMutation.isPending && grabbingKey === rowKey;
                  const decision = cand.decision ?? null;
                  const isRejected = decision !== null && !decision.approved;
                  return (
                    <tr key={rowKey}>
                      <td>
                        <span className="badge badge-ok">{cand.protocol}</span>
                      </td>
                      <td>{cand.title}</td>
                      <td>
                        {cand.indexer_name} <small>(P{cand.indexer_priority})</small>
                      </td>
                      <td>{formatBytes(cand.size_bytes)}</td>
                      <td>{formatAge(cand.age_hours)}</td>
                      <td>
                        {cand.protocol === "torrent"
                          ? `${cand.seeders ?? 0}S / ${cand.leechers ?? 0}L`
                          : `${cand.grabs ?? 0} grabs`}
                      </td>
                      <td>
                        {decision ? (
                          <div data-testid={`decision-${rowKey}`}>
                            <span
                              className={`badge ${decision.approved ? "badge-ok" : "badge-error"}`}
                              style={{ marginRight: "0.25rem" }}
                            >
                              {decision.approved ? "Approved" : "Rejected"}
                            </span>
                            <small>
                              {decision.quality_title} · Score {decision.total_score}
                            </small>
                            {decision.matched_custom_formats.length > 0 ? (
                              <div style={{ fontSize: "0.78rem" }}>
                                CF: {decision.matched_custom_formats.join(", ")}
                              </div>
                            ) : null}
                            {decision.rejections.length > 0 ? (
                              <ul
                                style={{
                                  margin: "0.2rem 0 0",
                                  paddingLeft: "1rem",
                                  fontSize: "0.78rem",
                                }}
                              >
                                {decision.rejections.map((rej, idx) => (
                                  <li key={`${rej.code}-${idx}`}>{rej.message}</li>
                                ))}
                              </ul>
                            ) : null}
                          </div>
                        ) : (
                          "—"
                        )}
                      </td>
                      <td>
                        {cand.flags.length > 0
                          ? cand.flags.map((flag) => (
                              <span
                                key={flag}
                                className={`badge ${
                                  flag === "freeleech" ? "badge-ok" : "badge-warning"
                                }`}
                                style={{ marginRight: "0.25rem" }}
                              >
                                {flag}
                              </span>
                            ))
                          : "—"}
                      </td>
                      <td>
                        <button
                          type="button"
                          className="btn btn-secondary"
                          disabled={grabMutation.isPending}
                          onClick={() => grabMutation.mutate({ candidate: cand, force: isRejected })}
                        >
                          {isGrabbing
                            ? "Grabbing..."
                            : isRejected
                              ? "Force Manual Grab"
                              : "Grab"}
                        </button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
