import { WorkspaceShell } from "../WorkspaceShell";
import type { WorkspaceProps } from "../registry";

export default function TvWorkspace({ workspace, isAdmin }: WorkspaceProps) {
  return (
    <WorkspaceShell
      workspace={workspace}
      isAdmin={isAdmin}
      tagline="Dedicated TV Series automation supporting Standard, Daily, and Anime numbering with season packs."
      hierarchyHint="Series → Season → Episode"
    />
  );
}
