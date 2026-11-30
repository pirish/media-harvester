import { WorkspaceShell } from "../WorkspaceShell";
import type { WorkspaceProps } from "../registry";

export default function MusicWorkspace({ workspace }: WorkspaceProps) {
  return (
    <WorkspaceShell
      workspace={workspace}
      tagline="Dedicated Music automation with lossless/lossy quality profiles and read-only audio tag validation."
      hierarchyHint="Artist → Release Group / Album → Track"
    />
  );
}
