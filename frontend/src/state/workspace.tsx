import { createContext, useCallback, useContext, useMemo } from "react";
import { useSearchParams } from "react-router-dom";
import type {
  Dependency,
  Host,
  Integration,
  Network,
  NetworkInterface,
  Operation,
  RoutingEntry,
  Tunnel,
} from "../api/types";
import { parseRef, refKey, type EntityRef, type InfrastructureGraph } from "../graph/model";

export interface Infrastructure {
  hosts: Host[];
  networks: Network[];
  interfaces: NetworkInterface[];
  tunnels: Tunnel[];
  dependencies: Dependency[];
  routes: RoutingEntry[];
  integrations: Integration[];
  hostById: Map<string, Host>;
  networkById: Map<string, Network>;
  tunnelById: Map<string, Tunnel>;
  graph: InfrastructureGraph;
}

export type WorkspaceName =
  | "overview"
  | "topology"
  | "hosts"
  | "tunnels"
  | "routes"
  | "dependencies"
  | "events"
  | "discovery"
  | "report";

export interface WorkspaceValue extends Infrastructure {
  operation: Operation;
}

export const WorkspaceContext = createContext<WorkspaceValue | null>(null);

export function useWorkspace(): WorkspaceValue {
  const value = useContext(WorkspaceContext);
  if (!value) throw new Error("useWorkspace must be used inside the workspace shell");
  return value;
}

type Params = Record<string, string | null | undefined>;

export function useWorkspacePath() {
  const { operation } = useWorkspace();
  return useCallback(
    (name: WorkspaceName, params: Params = {}) => {
      const query = new URLSearchParams();
      for (const [key, value] of Object.entries(params)) if (value) query.set(key, value);
      return `/operations/${operation.id}/${name}${query.size ? `?${query}` : ""}`;
    },
    [operation.id],
  );
}

/** View state lives in the URL, so every selection and analysis can be shared or reloaded. */
export function useViewParams(): [URLSearchParams, (changes: Params) => void] {
  const [params, setParams] = useSearchParams();
  const update = useCallback(
    (changes: Params) =>
      setParams(
        (current) => {
          const next = new URLSearchParams(current);
          for (const [key, value] of Object.entries(changes)) {
            if (value) next.set(key, value);
            else next.delete(key);
          }
          return next;
        },
        { replace: true },
      ),
    [setParams],
  );
  return [params, update];
}

export function useSelection(): [EntityRef | null, (ref: EntityRef | null) => void] {
  const [params, update] = useViewParams();
  const raw = params.get("sel");
  const selection = useMemo(() => parseRef(raw), [raw]);
  const select = useCallback(
    (ref: EntityRef | null) => update({ sel: ref && refKey(ref) }),
    [update],
  );
  return [selection, select];
}
