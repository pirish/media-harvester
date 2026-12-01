import { WorkspaceShell } from "../WorkspaceShell";
import type { WorkspaceProps } from "../registry";

export default function MoviesWorkspace({ workspace, isAdmin }: WorkspaceProps) {
  return (
    <WorkspaceShell
      workspace={workspace}
      isAdmin={isAdmin}
      tagline="Dedicated Movies curation, collections, availability tracking, and clean video library organization."
      hierarchyHint="Collection → Movie → Edition"
    />
  );
}
