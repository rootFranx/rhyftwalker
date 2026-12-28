import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { request } from "./client";
import type {
  DeletedOperation,
  Dependency,
  DependencyImpact,
  DiscoveryJob,
  DiscoveryScope,
  Host,
  Integration,
  Network,
  NetworkInterface,
  Observation,
  Operation,
  OperationEvent,
  Reachability,
  RecordType,
  RemovalPreview,
  RouteAlternatives,
  RoutingEntry,
  SinglePointsOfFailure,
  Tunnel,
} from "./types";

/** No push channel exists yet, so recorded state is re-read on an interval. */
const POLL_MS = 15_000;
/** While a scan runs, its progress is what the operator is watching. */
const JOB_POLL_MS = 1_500;
export const EVENT_PAGE_SIZE = 100;

export function useOperations() {
  return useQuery({
    queryKey: ["operations"],
    queryFn: ({ signal }) => request<Operation[]>("/operations", { signal }),
  });
}

/** Everything under ["op", id] is invalidated together after any write. */
function useOperationList<T>(operationId: string, resource: string) {
  return useQuery({
    queryKey: ["op", operationId, resource],
    queryFn: ({ signal }) =>
      request<T[]>(`/${resource}`, { params: { operation_id: operationId }, signal }),
    refetchInterval: POLL_MS,
  });
}

export const useHosts = (op: string) => useOperationList<Host>(op, "hosts");
export const useNetworks = (op: string) => useOperationList<Network>(op, "networks");
export const useInterfaces = (op: string) =>
  useOperationList<NetworkInterface>(op, "network-interfaces");
export const useTunnels = (op: string) => useOperationList<Tunnel>(op, "tunnels");
export const useDependencies = (op: string) => useOperationList<Dependency>(op, "dependencies");

export const useRoutingEntries = (op: string) => useOperationList<RoutingEntry>(op, "routing-entries");
export const useIntegrations = (op: string) => useOperationList<Integration>(op, "integrations");
export const useScopes = (op: string) => useOperationList<DiscoveryScope>(op, "discovery/scopes");
/** Every source's account of every record. Only read where it is shown. */
export const useObservations = (op: string) => useOperationList<Observation>(op, "observations");

/** What has been said about one record, by whom. */
export function useObservationsOf(operationId: string, recordId: string) {
  return useQuery({
    queryKey: ["op", operationId, "observations", recordId],
    queryFn: ({ signal }) =>
      request<Observation[]>("/observations", {
        params: { operation_id: operationId, entity_id: recordId },
        signal,
      }),
    refetchInterval: POLL_MS,
  });
}

export const isActive = (job: DiscoveryJob) => job.status === "queued" || job.status === "running";

/** Reads faster while a job runs, and re-reads everything once it ends. */
export function useJobs(operationId: string) {
  const client = useQueryClient();
  const queryKey = ["op", operationId, "discovery/jobs"];
  return useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const before = client.getQueryData<DiscoveryJob[]>(queryKey);
      const jobs = await request<DiscoveryJob[]>("/discovery/jobs", {
        params: { operation_id: operationId },
        signal,
      });
      const ended = before?.some((old) => isActive(old) && !jobs.some((job) => job.id === old.id && isActive(job)));
      if (ended) invalidateRecords(client, operationId);
      return jobs;
    },
    refetchInterval: (query) => (query.state.data?.some(isActive) ? JOB_POLL_MS : POLL_MS),
  });
}

function invalidateRecords(client: QueryClient, operationId: string) {
  void client.invalidateQueries({
    queryKey: ["op", operationId],
    predicate: (query) => query.queryKey[2] !== "discovery/jobs",
  });
}

export function useIntegrationFiles() {
  return useQuery({
    queryKey: ["integration-files"],
    queryFn: ({ signal }) => request<string[]>("/integrations/files", { signal }),
  });
}

export function useEvents(operationId: string) {
  return useInfiniteQuery({
    queryKey: ["op", operationId, "events"],
    queryFn: ({ pageParam, signal }) =>
      request<OperationEvent[]>("/events", {
        params: { operation_id: operationId, limit: EVENT_PAGE_SIZE, before_id: pageParam },
        signal,
      }),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) => (last.length < EVENT_PAGE_SIZE ? undefined : last.at(-1)?.id),
    refetchInterval: POLL_MS,
  });
}

export function useReachability(operationId: string, sourceId: string | null) {
  return useQuery({
    queryKey: ["op", operationId, "reachable", sourceId],
    enabled: sourceId !== null,
    queryFn: ({ signal }) =>
      request<Reachability>("/routes/reachable", {
        params: { operation_id: operationId, source_host_id: sourceId! },
        signal,
      }),
    refetchInterval: POLL_MS,
  });
}

export function useAlternatives(
  operationId: string,
  sourceId: string | null,
  destinationId: string | null,
  k: number,
) {
  return useQuery({
    queryKey: ["op", operationId, "alternatives", sourceId, destinationId, k],
    enabled: sourceId !== null && destinationId !== null && sourceId !== destinationId,
    queryFn: ({ signal }) =>
      request<RouteAlternatives>("/routes/alternatives", {
        params: {
          operation_id: operationId,
          source_host_id: sourceId!,
          destination_host_id: destinationId!,
          k,
        },
        signal,
      }),
    refetchInterval: POLL_MS,
  });
}

export function useSinglePointsOfFailure(
  operationId: string,
  sourceId: string | null,
  destinationIds: string[],
) {
  return useQuery({
    queryKey: ["op", operationId, "spof", sourceId, destinationIds],
    enabled: sourceId !== null && destinationIds.length > 0,
    queryFn: ({ signal }) =>
      request<SinglePointsOfFailure>("/routes/single-points-of-failure", {
        params: {
          operation_id: operationId,
          source_host_id: sourceId!,
          destination_host_ids: destinationIds,
        },
        signal,
      }),
    refetchInterval: POLL_MS,
  });
}

export function useImpact(operationId: string, tunnelId: string | null) {
  return useQuery({
    queryKey: ["op", operationId, "impact", tunnelId],
    enabled: tunnelId !== null,
    queryFn: ({ signal }) =>
      request<DependencyImpact>(`/dependencies/${tunnelId}/impact`, { signal }),
    refetchInterval: POLL_MS,
  });
}

export function useCreateOperation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) =>
      request<Operation>("/operations", { method: "POST", body: { name } }),
    onSuccess: (operation) => {
      client.setQueryData<Operation[]>(["operations"], (old) => [...(old ?? []), operation]);
      return client.invalidateQueries({ queryKey: ["operations"] });
    },
  });
}

export function useDeletedOperations() {
  return useQuery({
    queryKey: ["operations", "deleted"],
    queryFn: ({ signal }) => request<DeletedOperation[]>("/operations/deleted", { signal }),
  });
}

export function useUpdateOperation(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { name?: string; status?: Operation["status"] }) =>
      request<Operation>(`/operations/${id}`, { method: "PATCH", body }),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ["operations"] }),
        client.invalidateQueries({ queryKey: ["op", id] }),
      ]),
  });
}

export function useOperationContents(id: string) {
  return useQuery({
    queryKey: ["op", id, "contents"],
    staleTime: 0,
    queryFn: ({ signal }) => request<Record<string, number>>(`/operations/${id}/contents`, { signal }),
  });
}

export function useDeleteOperation(id: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { confirm_name: string; erase_history: boolean }) =>
      request<null>(`/operations/${id}/delete`, { method: "POST", body }),
    onSuccess: () => {
      client.removeQueries({ queryKey: ["op", id] });
      return client.invalidateQueries({ queryKey: ["operations"] });
    },
  });
}

/** Always asked afresh: it is the basis for something that cannot be undone. */
export function useRemovalPreview(operationId: string, type: RecordType, id: string) {
  return useQuery({
    queryKey: ["op", operationId, "removal", type, id],
    staleTime: 0,
    gcTime: 0,
    queryFn: ({ signal }) => request<RemovalPreview>(`/records/${type}/${id}/removal`, { signal }),
  });
}

export interface WriteRequest {
  method: "POST" | "PATCH" | "DELETE";
  path: string;
  body?: unknown;
}

/** Any write can change derived intelligence, so the whole operation is re-read. */
export function useWrite(operationId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ method, path, body }: WriteRequest) => request<unknown>(path, { method, body }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["op", operationId] }),
  });
}

