import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { request } from "./client";
import type {
  Dependency,
  DependencyImpact,
  Host,
  Network,
  NetworkInterface,
  Operation,
  OperationEvent,
  Reachability,
  RouteAlternatives,
  SinglePointsOfFailure,
  Tunnel,
} from "./types";

/** No push channel exists yet, so recorded state is re-read on an interval. */
const POLL_MS = 15_000;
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

export interface WriteRequest {
  method: "POST" | "PATCH";
  path: string;
  body: unknown;
}

/** Any write can change derived intelligence, so the whole operation is re-read. */
export function useWrite(operationId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ method, path, body }: WriteRequest) => request<unknown>(path, { method, body }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["op", operationId] }),
  });
}

