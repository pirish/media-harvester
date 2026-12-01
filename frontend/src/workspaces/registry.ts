import type { ComponentType } from "react";
import type { MediaType, WorkspaceDescriptor } from "../api/client";

export interface WorkspaceProps {
  workspace: WorkspaceDescriptor;
  isAdmin?: boolean;
}

export type LazyWorkspaceLoader = () => Promise<{
  default: ComponentType<WorkspaceProps>;
}>;

/**
 * Dynamic import map keyed strictly by canonical MediaType.
 * Disabled media workspaces are never invoked by the router and their chunks are never fetched.
 */
export const WORKSPACE_LOADERS: Record<MediaType, LazyWorkspaceLoader> = {
  movies: () => import("./movies/index"),
  audiobooks: () => import("./audiobooks/index"),
  tv: () => import("./tv/index"),
  music: () => import("./music/index"),
  books: () => import("./books/index"),
};
