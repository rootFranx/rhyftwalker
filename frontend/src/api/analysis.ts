import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../state/workspace";
import { request } from "./client";
import type { RouteReach, RouteTrace, SinglePointsOfFailure } from "./types";

/** Records also grow old without changing, so an answer is not kept for ever. */
const REFRESH_MS = 60_000;

const versions = new WeakMap<object, number>();
let last = 0;
function versionOf(records: object): number {
  const known = versions.get(records);
  if (known !== undefined) return known;
  versions.set(records, ++last);
  return last;
}

/**
 * A question about routes. It is asked again when a record it depends on has
 * changed, not every time the records are read: a list that came back the same
 * is the same object.
 */
function useAnalysis<T>(path: string, params: Record<string, string | number | undefined>, enabled: boolean) {
  const { operation, hosts, networks, interfaces, tunnels, routes, dependencies } = useWorkspace();
  const revision = [hosts, networks, interfaces, tunnels, routes, dependencies].map(versionOf).join();
  const question = ["op", operation.id, path, params];
  return useQuery({
    queryKey: [...question, revision],
    enabled,
    queryFn: ({ signal }) => request<T>(path, { params: { operation_id: operation.id, ...params }, signal }),
    // The last answer stays up while the same question is asked again.
    placeholderData: (previous, query) =>
      JSON.stringify(query?.queryKey.slice(0, -1)) === JSON.stringify(question) ? previous : undefined,
    staleTime: REFRESH_MS,
    gcTime: REFRESH_MS,
    refetchInterval: REFRESH_MS,
  });
}

/** Places are kept in the address as a bare host id, "network:<id>", or what was typed. */
export function usePlace(): (value: string) => string {
  const { hostById } = useWorkspace();
  return (value) => (hostById.has(value) ? `host:${value}` : value);
}

export function useReach(from: string | null) {
  const place = usePlace();
  return useAnalysis<RouteReach>("/routes/reach", { source: from ? place(from) : undefined }, from !== null);
}

export interface TraceOptions {
  port?: number;
  protocol?: "tcp" | "udp";
  k?: number;
}

export function useTrace(from: string | null, to: string | null, options: TraceOptions = {}) {
  const place = usePlace();
  const params = { source: from ? place(from) : undefined, destination: to ? place(to) : undefined, ...options };
  return useAnalysis<RouteTrace>("/routes/trace", params, from !== null && to !== null && from !== to);
}

/** What cuts off `to`, or with no `to` any host at all. Only asked from a host. */
export function useWeakPoints(from: string | null, to: string | null) {
  const { hostById } = useWorkspace();
  const enabled = from !== null && hostById.has(from) && (to === null || (hostById.has(to) && to !== from));
  return useAnalysis<SinglePointsOfFailure>(
    "/routes/single-points-of-failure",
    { source_host_id: from ?? undefined, ...(to ? { destination_host_ids: to } : { every_host: "true" }) },
    enabled,
  );
}
