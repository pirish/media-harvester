import { WorkspaceShell } from "../WorkspaceShell";
import type { WorkspaceProps } from "../registry";

export default function BooksWorkspace({ workspace }: WorkspaceProps) {
  return (
    <WorkspaceShell
      workspace={workspace}
      tagline="Dedicated eBooks automation validating EPUB, AZW3, MOBI, PDF, and CBZ imports into clean author folders."
      hierarchyHint="Author → Series → Book → Edition"
    />
  );
}
