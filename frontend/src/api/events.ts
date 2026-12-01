import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";

/** Subscribes to RBAC-filtered SSE updates and refreshes live tasks/health queries. */
export function useSystemEvents(enabled: boolean): void {
  const queryClient = useQueryClient();

  useEffect(() => {
    if (!enabled || typeof EventSource === "undefined") {
      return;
    }
    const source = new EventSource("/api/v1/system/events", { withCredentials: true });

    const refreshTasks = () => {
      void queryClient.invalidateQueries({ queryKey: ["tasks"] });
      void queryClient.invalidateQueries({ queryKey: ["taskRuns"] });
    };
    const refreshHealth = () => {
      void queryClient.invalidateQueries({ queryKey: ["health"] });
      void queryClient.invalidateQueries({ queryKey: ["systemStatus"] });
    };
    const refreshPlugins = () => {
      void queryClient.invalidateQueries({ queryKey: ["pluginInstances"] });
      void queryClient.invalidateQueries({ queryKey: ["health"] });
    };

    source.addEventListener("task.queued", refreshTasks);
    source.addEventListener("task.running", refreshTasks);
    source.addEventListener("task.succeeded", refreshTasks);
    source.addEventListener("task.failed", refreshTasks);
    source.addEventListener("task.updated", refreshTasks);
    source.addEventListener("task.canceled", refreshTasks);
    source.addEventListener("health.updated", refreshHealth);
    source.addEventListener("plugin.health.updated", refreshPlugins);

    return () => {
      source.close();
    };
  }, [enabled, queryClient]);
}
