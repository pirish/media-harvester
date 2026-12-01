import { type FormEvent, useState } from "react";
import { useMutation } from "@tanstack/react-query";
import {
  apiClient,
  type MediaSearchRequest,
  type MediaSearchResponse,
  type MediaType,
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
                  <th>Flags</th>
                </tr>
              </thead>
              <tbody>
                {result.candidates.map((cand) => (
                  <tr key={`${cand.indexer_id}-${cand.guid}`}>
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
                  </tr>
                ))}
              </tbody>
            </table>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
