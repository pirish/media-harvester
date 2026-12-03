import { useEffect, useState } from "react";
import { fleetApi, type PeerHealthSnapshot, type PeerHealthStatus } from "../api/fleet";

const STATUS_DOT_COLOR: Record<PeerHealthStatus, string> = {
  healthy: "#16a34a",
  degraded: "#d97706",
  unreachable: "#dc2626",
  unknown: "#64748b",
};

export function PeerSwitcher() {
  const [peers, setPeers] = useState<PeerHealthSnapshot[]>([]);

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const data = await fleetApi.listPeers();
        if (active && Array.isArray(data)) {
          setPeers(data);
        }
      } catch {
        // Non-blocking: peer fetch failures must never interrupt local UI
      }
    };
    void load();
    const timer = window.setInterval(() => void load(), 30_000);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, []);

  if (peers.length === 0) {
    return null;
  }

  return (
    <nav aria-label="Fleet Peer Instances" className="switcher" data-testid="peer-switcher">
      <small>Fleet Peers</small>
      {peers.map((peer) => (
        <a
          key={peer.instance_id}
          href={peer.public_url}
          className="nav-link"
          title={
            peer.detail
              ? `${peer.display_name} (${peer.status}: ${peer.detail})`
              : `${peer.display_name} (${peer.status})`
          }
          style={{ justifyContent: "space-between" }}
        >
          <span style={{ display: "inline-flex", alignItems: "center", gap: "0.45rem" }}>
            <span className="nav-dot" style={{ background: peer.accent_color }} />
            <span>{peer.display_name}</span>
          </span>
          <span
            data-testid={`peer-status-${peer.instance_id}`}
            aria-label={`${peer.display_name} status ${peer.status}`}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: "0.25rem",
              fontSize: "0.72rem",
              opacity: 0.9,
            }}
          >
            <span
              style={{
                width: 8,
                height: 8,
                borderRadius: "50%",
                display: "inline-block",
                background: STATUS_DOT_COLOR[peer.status],
              }}
            />
            <span>{peer.status}</span>
          </span>
        </a>
      ))}
    </nav>
  );
}
