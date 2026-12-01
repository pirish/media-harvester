import { WorkspaceShell } from "../WorkspaceShell";
import type { WorkspaceProps } from "../registry";

export default function MusicWorkspace({ workspace, isAdmin }: WorkspaceProps) {
  return (
    <WorkspaceShell
      workspace={workspace}
      isAdmin={isAdmin}
      tagline="Dedicated Music automation with lossless/lossy quality profiles and read-only audio tag validation."
      hierarchyHint="Artist → Release Group / Album → Track"
    />
  );
}
