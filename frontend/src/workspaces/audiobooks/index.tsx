import { WorkspaceShell } from "../WorkspaceShell";
import type { WorkspaceProps } from "../registry";

export default function AudiobooksWorkspace({ workspace, isAdmin }: WorkspaceProps) {
  return (
    <WorkspaceShell
      workspace={workspace}
      isAdmin={isAdmin}
      tagline="Dedicated Audiobooks automation with narrator, duration, abridgment, and M4B/MP3/FLAC set verification."
      hierarchyHint="Author → Series → Audiobook (Narrator / Edition)"
    />
  );
}
