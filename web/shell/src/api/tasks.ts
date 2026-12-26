import { keepPreviousData, useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, must } from "./client";
import { putTask, qk } from "./liveCache";
import type { Task, TaskCreate, TaskState, TaskUpdate } from "./types";

/** Tasks under way, pinned, or finished lately; the left column's. */
export function useFollowedTasks() {
  return useQuery({
    queryKey: qk.following,
    queryFn: async () => must(await api.GET("/api/tasks", { params: { query: { following: true, limit: 200 } } })),
  });
}

export function useTask(id: string | null | undefined) {
  return useQuery({
    queryKey: qk.task(id ?? ""),
    enabled: !!id,
    queryFn: async () => must(await api.GET("/api/tasks/{taskId}", { params: { path: { taskId: id! } } })),
  });
}

interface TaskFilter {
  state?: TaskState;
  archived?: boolean;
  bot?: string;
  project?: string;
  q?: string;
  /** Rows a page holds. */
  limit?: number;
}

const PAGE = 30;

/** Tasks matching `filter`, a page at a time. */
export function useTaskList(filter: TaskFilter, enabled = true) {
  return useInfiniteQuery({
    queryKey: ["tasks", "list", filter],
    enabled,
    initialPageParam: "",
    placeholderData: keepPreviousData,
    queryFn: async ({ pageParam }) =>
      must(
        await api.GET("/api/tasks", {
          params: {
            query: {
              limit: filter.limit ?? PAGE,
              ...(filter.state ? { state: filter.state } : {}),
              ...(filter.archived ? { archived: true } : {}),
              ...(filter.bot ? { bot_id: filter.bot } : {}),
              ...(filter.project ? { project_id: filter.project } : {}),
              ...(filter.q ? { q: filter.q } : {}),
              ...(pageParam ? { cursor: pageParam } : {}),
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.next_cursor || undefined,
  });
}

export function useOpenTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async (body: TaskCreate) => must(await api.POST("/api/tasks", { body })),
    onSuccess: (task) => putTask(qc, task),
  });
}

/** Stops a task's Bot and its Workers; what it became comes in by itself. */
export function useStopTask() {
  return useMutation({
    mutationFn: async (id: string) => must(await api.POST("/api/tasks/{taskId}/stop", { params: { path: { taskId: id } } })),
  });
}

export function useUpdateTask() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, ...body }: { id: string } & TaskUpdate) =>
      must(await api.PATCH("/api/tasks/{taskId}", { params: { path: { taskId: id } }, body })),
    onMutate: ({ id, seen }) => {
      if (seen === undefined) return;
      const task = qc.getQueryData<Task>(qk.task(id));
      if (task) putTask(qc, { ...task, seen });
    },
    onSuccess: (task) => putTask(qc, task),
  });
}
