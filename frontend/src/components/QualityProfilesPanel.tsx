import { type FormEvent, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  apiClient,
  type CustomFormat,
  type MediaType,
  type QualityDefinition,
  type QualityProfile,
  type ReleaseProfile,
} from "../api/client";

interface QualityProfilesPanelProps {
  mediaType: MediaType;
  displayName: string;
}

export function QualityProfilesPanel({ mediaType, displayName }: QualityProfilesPanelProps) {
  const queryClient = useQueryClient();
  const [banner, setBanner] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // New Custom Format state
  const [cfName, setCfName] = useState("");
  const [cfPattern, setCfPattern] = useState("");

  // New Release Profile state
  const [rpName, setRpName] = useState("");
  const [rpMustNot, setRpMustNot] = useState("");

  const defsQuery = useQuery({
    queryKey: ["qualityDefs", mediaType],
    queryFn: async (): Promise<QualityDefinition[]> => {
      try {
        const res = await apiClient.fetchQualityDefinitions(mediaType);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });

  const profilesQuery = useQuery({
    queryKey: ["qualityProfiles", mediaType],
    queryFn: async (): Promise<QualityProfile[]> => {
      try {
        const res = await apiClient.fetchQualityProfiles(mediaType);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });

  const cfsQuery = useQuery({
    queryKey: ["customFormats", mediaType],
    queryFn: async (): Promise<CustomFormat[]> => {
      try {
        const res = await apiClient.fetchCustomFormats(mediaType);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });

  const rpsQuery = useQuery({
    queryKey: ["releaseProfiles", mediaType],
    queryFn: async (): Promise<ReleaseProfile[]> => {
      try {
        const res = await apiClient.fetchReleaseProfiles(mediaType);
        return Array.isArray(res) ? res : [];
      } catch {
        return [];
      }
    },
  });

  const createCfMutation = useMutation({
    mutationFn: () =>
      apiClient.createCustomFormat(mediaType, {
        name: cfName.trim(),
        include_when_renaming: false,
        conditions: [
          {
            name: cfName.trim(),
            condition_type: "release_title",
            pattern: cfPattern.trim(),
            negate: false,
            required: true,
          },
        ],
      }),
    onSuccess: () => {
      setCfName("");
      setCfPattern("");
      setErrorMsg(null);
      setBanner("Custom Format created.");
      void queryClient.invalidateQueries({ queryKey: ["customFormats", mediaType] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create Custom Format");
    },
  });

  const deleteCfMutation = useMutation({
    mutationFn: (id: string) => apiClient.deleteCustomFormat(mediaType, id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["customFormats", mediaType] });
    },
  });

  const createRpMutation = useMutation({
    mutationFn: () =>
      apiClient.createReleaseProfile(mediaType, {
        name: rpName.trim(),
        enabled: true,
        must_contain: [],
        must_not_contain: rpMustNot
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
        preferred: [],
        tags: [],
      }),
    onSuccess: () => {
      setRpName("");
      setRpMustNot("");
      setErrorMsg(null);
      setBanner("Release Profile created.");
      void queryClient.invalidateQueries({ queryKey: ["releaseProfiles", mediaType] });
    },
    onError: (err: unknown) => {
      setErrorMsg(err instanceof Error ? err.message : "Failed to create Release Profile");
    },
  });

  const deleteRpMutation = useMutation({
    mutationFn: (id: string) => apiClient.deleteReleaseProfile(mediaType, id),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["releaseProfiles", mediaType] });
    },
  });

  const handleCfSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!cfName.trim() || !cfPattern.trim()) {
      setErrorMsg("Custom Format name and pattern are required.");
      return;
    }
    createCfMutation.mutate();
  };

  const handleRpSubmit = (e: FormEvent) => {
    e.preventDefault();
    if (!rpName.trim()) {
      setErrorMsg("Release Profile name is required.");
      return;
    }
    createRpMutation.mutate();
  };

  const defs = Array.isArray(defsQuery.data) ? defsQuery.data : [];
  const profiles = Array.isArray(profilesQuery.data) ? profilesQuery.data : [];
  const cfs = Array.isArray(cfsQuery.data) ? cfsQuery.data : [];
  const rps = Array.isArray(rpsQuery.data) ? rpsQuery.data : [];

  return (
    <div className="card" data-testid={`quality-profiles-${mediaType}`}>
      <h2>{displayName} Quality &amp; Release Profiles</h2>
      {banner ? <p role="status">{banner}</p> : null}
      {errorMsg ? <p role="alert">{errorMsg}</p> : null}

      <h3>Quality Profiles</h3>
      {profiles.length > 0 ? (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Cutoff</th>
              <th>Upgrades</th>
              <th>Min CF Score</th>
              <th>Preferred Protocol</th>
            </tr>
          </thead>
          <tbody>
            {profiles.map((p) => (
              <tr key={p.profile_id}>
                <td>
                  {p.name} {p.is_default ? <small>(default)</small> : null}
                </td>
                <td>
                  <code>{p.cutoff_quality_id}</code>
                </td>
                <td>{p.upgrade_allowed ? "Enabled" : "Disabled"}</td>
                <td>{p.min_custom_format_score}</td>
                <td>{p.preferred_protocol}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p>No Quality Profiles loaded.</p>
      )}

      <details style={{ marginTop: "0.75rem" }}>
        <summary>Quality Definitions ({defs.length})</summary>
        {defs.length > 0 ? (
          <table style={{ marginTop: "0.5rem" }}>
            <thead>
              <tr>
                <th>Quality</th>
                <th>Sizing Mode</th>
                <th>Min</th>
                <th>Preferred</th>
                <th>Max</th>
              </tr>
            </thead>
            <tbody>
              {defs.map((d) => (
                <tr key={d.definition_id}>
                  <td>{d.title}</td>
                  <td>{d.sizing_mode}</td>
                  <td>{d.min_size}</td>
                  <td>{d.preferred_size}</td>
                  <td>{d.max_size === 0 ? "Unlimited" : d.max_size}</td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : null}
      </details>

      <h3 style={{ marginTop: "1rem" }}>Custom Formats</h3>
      {cfs.length > 0 ? (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Conditions</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {cfs.map((cf) => (
              <tr key={cf.format_id}>
                <td>{cf.name}</td>
                <td>{cf.conditions.map((c) => `${c.condition_type}:${c.pattern}`).join(", ")}</td>
                <td>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => deleteCfMutation.mutate(cf.format_id)}
                  >
                    Delete Format
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p>No Custom Formats configured.</p>
      )}
      <form onSubmit={handleCfSubmit} className="form-stack" style={{ marginTop: "0.5rem" }}>
        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
          <label className="form-stack">
            <span>Format Name</span>
            <input
              className="input"
              placeholder="HDR"
              value={cfName}
              onChange={(e) => setCfName(e.target.value)}
            />
          </label>
          <label className="form-stack">
            <span>Match Pattern</span>
            <input
              className="input"
              placeholder="HDR|DV"
              value={cfPattern}
              onChange={(e) => setCfPattern(e.target.value)}
            />
          </label>
        </div>
        <div>
          <button type="submit" className="btn btn-secondary" disabled={createCfMutation.isPending}>
            Add Custom Format
          </button>
        </div>
      </form>

      <h3 style={{ marginTop: "1rem" }}>Release Profiles</h3>
      {rps.length > 0 ? (
        <table>
          <thead>
            <tr>
              <th>Name</th>
              <th>Must Not Contain</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {rps.map((rp) => (
              <tr key={rp.profile_id}>
                <td>{rp.name}</td>
                <td>{rp.must_not_contain.join(", ") || "—"}</td>
                <td>
                  <button
                    type="button"
                    className="btn btn-secondary"
                    onClick={() => deleteRpMutation.mutate(rp.profile_id)}
                  >
                    Delete Release Profile
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <p>No Release Profiles configured.</p>
      )}
      <form onSubmit={handleRpSubmit} className="form-stack" style={{ marginTop: "0.5rem" }}>
        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap" }}>
          <label className="form-stack">
            <span>Release Profile Name</span>
            <input
              className="input"
              placeholder="Block Junk"
              value={rpName}
              onChange={(e) => setRpName(e.target.value)}
            />
          </label>
          <label className="form-stack">
            <span>Must Not Contain (comma-separated)</span>
            <input
              className="input"
              placeholder="CAM, KORSUB"
              value={rpMustNot}
              onChange={(e) => setRpMustNot(e.target.value)}
            />
          </label>
        </div>
        <div>
          <button type="submit" className="btn btn-secondary" disabled={createRpMutation.isPending}>
            Add Release Profile
          </button>
        </div>
      </form>
    </div>
  );
}
