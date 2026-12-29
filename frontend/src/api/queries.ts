import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { usePollInterval } from "../state/live";
import { request, type ParamValue } from "./client";
import type {
  Alert,
  AlertCount,
  AttentionItem,
  DeletedOperation,
  Dependency,
  DependencyImpact,
  DiscoveryJob,
  DiscoveryScope,
  Host,
  Integration,
  Network,
  NetworkInterface,
  Note,
  Observation,
  Operation,
  OperationEvent,
  RecordType,
  RemovalPreview,
  RoutingEntry,
  ScopeCheck,
  ScopeReport,
  Tunnel,
} from "./types";

/** While a scan runs, its progress is what the operator is watching. */
const JOB_POLL_MS = 1_500;
export const EVENT_PAGE_SIZE = 100;

export function useOperations() {
  return useQuery({
    queryKey: ["operations"],
    queryFn: ({ signal }) => request<Operation[]>("/operations", { signal }),
  });
}

/** Everything under ["op", id] is read again together, after any write and whenever the backend reports a change. */
function useOperationList<T>(operationId: string, resource: string) {
  const refetchInterval = usePollInterval();
  return useQuery({
    queryKey: ["op", operationId, resource],
    queryFn: ({ signal }) =>
      request<T[]>(`/${resource}`, { params: { operation_id: operationId }, signal }),
    refetchInterval,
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
/** What operators wrote about the records. */
export const useNotes = (op: string) => useOperationList<Note>(op, "notes");
/** Every source's account of every record. Only read where it is shown. */
export const useObservations = (op: string) => useOperationList<Observation>(op, "observations");

/** What has been said about one record, by whom. */
export function useObservationsOf(operationId: string, recordId: string) {
  const refetchInterval = usePollInterval();
  return useQuery({
    queryKey: ["op", operationId, "observations", recordId],
    queryFn: ({ signal }) =>
      request<Observation[]>("/observations", {
        params: { operation_id: operationId, entity_id: recordId },
        signal,
      }),
    refetchInterval,
  });
}

export const isActive = (job: DiscoveryJob) => job.status === "queued" || job.status === "running";

/** Reads faster while a job runs, and re-reads everything once it ends. */
export function useJobs(operationId: string) {
  const otherwise = usePollInterval();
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
    refetchInterval: (query) => (query.state.data?.some(isActive) ? JOB_POLL_MS : otherwise),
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

/** What to look for in the whole log. All of it has to hold. */
export type EventFilter = Record<string, ParamValue>;

export function useEvents(operationId: string, filter: EventFilter = {}) {
  const refetchInterval = usePollInterval();
  return useInfiniteQuery({
    queryKey: ["op", operationId, "events", filter],
    queryFn: ({ pageParam, signal }) =>
      request<OperationEvent[]>("/events", {
        params: { ...filter, operation_id: operationId, limit: EVENT_PAGE_SIZE, before_id: pageParam },
        signal,
      }),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (last) => (last.length < EVENT_PAGE_SIZE ? undefined : last.at(-1)?.id),
    refetchInterval,
  });
}

export function useEventCount(operationId: string, filter: EventFilter) {
  return useQuery({
    queryKey: ["op", operationId, "event-count", filter],
    queryFn: ({ signal }) =>
      request<{ total: number }>("/events/count", { params: { ...filter, operation_id: operationId }, signal }),
  });
}

/** Active ones, then the latest that ended. */
export const useAlerts = (op: string) => useOperationList<Alert>(op, "alerts");
/** What to deal with first, why, and how. */
export const useAttention = (op: string) => useOperationList<AttentionItem>(op, "attention");

export function useAlertCounts() {
  return useQuery({
    queryKey: ["operations", "alerts"],
    queryFn: ({ signal }) => request<AlertCount[]>("/alerts/counts", { signal }),
    refetchInterval: 10_000,
  });
}

/** Which records are not inside the engagement. */
export function useScopeReport(operationId: string) {
  return useQuery({
    queryKey: ["op", operationId, "scope"],
    queryFn: ({ signal }) => request<ScopeReport>(`/operations/${operationId}/scope`, { signal }),
  });
}

/** What the server would say to scanning a range. Asked again on every change. */
export function useScopeCheck(operationId: string, cidr: string, exclusions: string[]) {
  return useQuery({
    queryKey: ["op", operationId, "scope-check", cidr, exclusions],
    enabled: cidr !== "",
    retry: false,
    queryFn: ({ signal }) =>
      request<ScopeCheck>(`/operations/${operationId}/scope/check`, { params: { cidr, exclusion: exclusions }, signal }),
  });
}

export function useImpact(operationId: string, tunnelId: string | null) {
  const refetchInterval = usePollInterval();
  return useQuery({
    queryKey: ["op", operationId, "impact", tunnelId],
    enabled: tunnelId !== null,
    queryFn: ({ signal }) =>
      request<DependencyImpact>(`/dependencies/${tunnelId}/impact`, { signal }),
    refetchInterval,
  });
}

export function useCreateOperation() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string } & Partial<Operation>) =>
      request<Operation>("/operations", { method: "POST", body }),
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
    onSuccess: async () => {
      // Its row goes first. What is still shown would otherwise be asked for again, and is gone.
      await client.invalidateQueries({ queryKey: ["operations"] });
      client.removeQueries({ queryKey: ["op", id] });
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

/** Any write can change derived intelligence, so the whole operation is re-read, and its name and dates. */
export function useWrite(operationId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ method, path, body }: WriteRequest) => request<unknown>(path, { method, body }),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ["op", operationId] }),
        client.invalidateQueries({ queryKey: ["operations"] }),
      ]),
  });
}

