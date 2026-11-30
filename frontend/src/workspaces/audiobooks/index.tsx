import { WorkspaceShell } from "../WorkspaceShell";
import type { WorkspaceProps } from "../registry";

export default function AudiobooksWorkspace({ workspace }: WorkspaceProps) {
  return (
    <WorkspaceShell
      workspace={workspace}
      tagline="Dedicated Audiobooks automation with narrator, duration, abridgment, and M4B/MP3/FLAC set verification."
      hierarchyHint="Author → Series → Audiobook (Narrator / Edition)"
    />
  );
}
