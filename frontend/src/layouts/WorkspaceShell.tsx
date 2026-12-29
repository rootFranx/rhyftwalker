import { replaceEqualDeep } from "@tanstack/react-query";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useParams } from "react-router-dom";
import {
  useDependencies,
  useHosts,
  useIntegrations,
  useInterfaces,
  useNetworks,
  useOperations,
  useRoutingEntries,
  useTunnels,
} from "../api/queries";
import type { Operation, Provenance } from "../api/types";
import { ErrorNote, Loading, Time } from "../components/common";
import { AlertsButton, AlertsDrawer, AlertStrip } from "../features/alerts/alerts";
import { RecordDrawer } from "../features/record/RecordDrawer";
import { assembleInfrastructure } from "../graph/assemble";
import type { InfrastructureGraph } from "../graph/model";
import { FALLBACK_MS, LiveProvider, useLiveStatus } from "../state/live";
import { RecorderContext, type RecordRequest } from "../state/recorder";
import { WorkspaceContext, type WorkspaceValue } from "../state/workspace";

const WORKSPACES = [
  ["overview", "Overview"],
  ["topology", "Topology"],
  ["hosts", "Hosts"],
  ["tunnels", "Tunnels"],
  ["routes", "Route Intelligence"],
  ["dependencies", "Dependencies"],
  ["events", "Events"],
] as const;

const RECORDABLE = [
  ["host", "Host"],
  ["network", "Network"],
  ["interface", "Interface"],
  ["tunnel", "Tunnel"],
  ["route", "Route"],
  ["dependency", "Dependency"],
] as const;

export function WorkspaceShell() {
  const { operationId = "" } = useParams();
  const operations = useOperations();
  const operation = operations.data?.find((item) => item.id === operationId);

  if (operation) {
    return (
      <LiveProvider key={operation.id} operationId={operation.id}>
        <LoadedShell operation={operation} />
      </LiveProvider>
    );
  }
  return (
    <main className="space-y-6 p-8">
      {operations.isPending && <Loading what="operation" />}
      {operations.error && <ErrorNote error={operations.error} retry={() => operations.refetch()} />}
      {operations.data && <p>No operation with this address exists.</p>}
      <Link to="/" className="link">
        All operations
      </Link>
    </main>
  );
}

function RecordMenu({ onChoose }: { onChoose: (request: RecordRequest) => void }) {
  const menu = useRef<HTMLDetailsElement>(null);
  const close = () => menu.current?.removeAttribute("open");
  return (
    <details
      ref={menu}
      className="relative z-20"
      onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && close()}
      onKeyDown={(e) => e.key === "Escape" && close()}
    >
      <summary className="btn btn-primary cursor-pointer list-none">Record</summary>
      <div className="absolute right-0 mt-1 w-40 border border-blood bg-surface py-1">
        {RECORDABLE.map(([form, label]) => (
          <button
            key={form}
            type="button"
            className="block w-full px-4 py-2 text-left hover:bg-blood"
            onClick={() => {
              close();
              onChoose({ form });
            }}
          >
            {label}
          </button>
        ))}
      </div>
    </details>
  );
}

/** Whether what is on the page can be trusted to be current. */
function LiveMark() {
  const status = useLiveStatus();
  const seconds = FALLBACK_MS / 1000;
  const [label, title, mark] = {
    live: ["Live", "Changes appear by themselves, usually within a second.", <circle key="m" cx="6" cy="6" r="4.5" fill="#F07835" />],
    connecting: ["Connecting", "Live updates are being set up.", <circle key="m" cx="6" cy="6" r="4" strokeDasharray="2.2 1.6" />],
    polling: [
      `Not live, checking every ${seconds} s`,
      "The live connection was lost. Records are read again on an interval until it is back, and nothing is missed.",
      <path key="m" d="M6 1.75a4.25 4.25 0 1 0 4.25 4.25M6 3.5V6l2 1.25" />,
    ],
    offline: ["Offline", "The backend cannot be reached. What is shown may be out of date.", <path key="m" d="M2 2l8 8M10 2l-8 8" strokeWidth="2" />],
  }[status ?? "connecting"];
  return (
    <span role="status" aria-label="Live updates" title={title as string} className="flex items-center gap-2 text-xs" data-live={status}>
      <svg viewBox="0 0 12 12" className="size-3" aria-hidden="true" fill="none" stroke={status === "offline" ? "#D62F32" : "#F5C76B"} strokeWidth="1.5">
        {mark}
      </svg>
      {label}
    </span>
  );
}

const navLink = ({ isActive }: { isActive: boolean }) =>
  `whitespace-nowrap border-b-2 px-5 py-2.5 transition-colors md:border-b-0 md:border-l-2 ${
    isActive ? "border-ember text-ivory" : "border-transparent text-ivory/65 hover:text-gold"
  }`;

const isWaiting = (record: Provenance) => record.review_status === "discovered";

/** Set apart from the workspaces: it is where their records come from. */
function DiscoveryLink({ operationId, waiting }: { operationId: string; waiting: number }) {
  return (
    <div className="flex md:mt-3 md:flex-col md:border-t md:border-blood/60 md:pt-3">
      <NavLink to={`/operations/${operationId}/discovery`} className={navLink}>
        Discovery
        {waiting > 0 && (
          <span className="ml-2 font-mono text-xs text-gold">
            {waiting}
            <span className="sr-only"> records waiting for review</span>
          </span>
        )}
      </NavLink>
    </div>
  );
}

function LoadedShell({ operation }: { operation: Operation }) {
  const [recording, setRecording] = useState<RecordRequest | null>(null);
  const [alertsOpen, setAlertsOpen] = useState(false);
  const openAlerts = useCallback(() => setAlertsOpen(true), []);
  const openRecorder = useCallback((request: RecordRequest) => setRecording(request), []);

  const hosts = useHosts(operation.id);
  const networks = useNetworks(operation.id);
  const interfaces = useInterfaces(operation.id);
  const tunnels = useTunnels(operation.id);
  const dependencies = useDependencies(operation.id);
  const routes = useRoutingEntries(operation.id);
  const integrations = useIntegrations(operation.id);
  const queries = [hosts, networks, interfaces, tunnels, dependencies, routes, integrations];
  const error = queries.find((query) => query.error)?.error;
  const refresh = () => queries.forEach((query) => void query.refetch());
  const readAt = Math.min(...queries.map((query) => query.dataUpdatedAt));

  // On a narrow screen the tabs scroll sideways and the current one may be out of view.
  const nav = useRef<HTMLElement>(null);
  const { pathname } = useLocation();
  useEffect(() => {
    nav.current?.querySelector("[aria-current=page]")?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [pathname]);

  // Unchanged responses keep their identity, so the graph is only rebuilt,
  // and the canvas only disturbed, when something recorded actually changed.
  const [h, n, i, t, d] = [hosts.data, networks.data, interfaces.data, tunnels.data, dependencies.data];
  const [r, g] = [routes.data, integrations.data];
  const drawn = useRef<InfrastructureGraph>();
  const value = useMemo<WorkspaceValue | null>(() => {
    if (!h || !n || !i || !t || !d || !r || !g) return null;
    // A routine re-check moves timestamps on most records and changes nothing drawn.
    const graph = assembleInfrastructure({ hosts: h, networks: n, interfaces: i, tunnels: t, routes: r });
    drawn.current = replaceEqualDeep(drawn.current, graph);
    return {
      operation,
      hosts: h,
      networks: n,
      interfaces: i,
      tunnels: t,
      dependencies: d,
      routes: r,
      integrations: g,
      hostById: new Map(h.map((item) => [item.id, item])),
      networkById: new Map(n.map((item) => [item.id, item])),
      tunnelById: new Map(t.map((item) => [item.id, item])),
      graph: drawn.current,
    };
  }, [operation, h, n, i, t, d, r, g]);

  const waiting = [h, n, t].reduce((sum, list) => sum + (list?.filter(isWaiting).length ?? 0), 0);

  // Within a workspace only: they name records and lead to them.
  const inside = (part: React.ReactNode) => value && <WorkspaceContext.Provider value={value}>{part}</WorkspaceContext.Provider>;

  return (
    <RecorderContext.Provider value={openRecorder}>
      <div className="grid h-dvh grid-cols-1 grid-rows-[auto_auto_minmax(0,1fr)] md:grid-cols-[12rem_minmax(0,1fr)] md:grid-rows-[auto_minmax(0,1fr)]">
        <div className="min-w-0 md:col-span-2">
        <header className="flex flex-wrap items-center gap-x-6 gap-y-2 border-b border-blood px-5 py-3">
          <Link to="/" className="font-medium tracking-tight hover:text-gold" title="All operations">
            RHYFTWALKER
          </Link>
          <h1 className="min-w-24 flex-1 truncate">{operation.name}</h1>
          <div className="ml-auto flex items-center gap-4">
            {error && value ? (
              <span role="status" className="flex items-center gap-2 text-xs">
                <span className="size-2 bg-crimson" aria-hidden="true" />
                Not updating since <Time value={new Date(readAt).toISOString()} />
                <button type="button" className="btn btn-quiet" onClick={refresh}>
                  Try again
                </button>
              </span>
            ) : (
              <LiveMark />
            )}
            {inside(<AlertsButton onOpen={openAlerts} />)}
            {operation.status === "archived" ? (
              <span className="border border-gold px-2.5 py-1 text-xs text-gold" title="Restore it from All operations to make changes. Its tools are not being checked.">
                Archived, read-only
              </span>
            ) : (
              value && <RecordMenu onChoose={setRecording} />
            )}
          </div>
        </header>
        {inside(<AlertStrip onOpen={openAlerts} />)}
        </div>
        <nav ref={nav} aria-label="Workspaces" className="flex overflow-x-auto border-b border-blood md:flex-col md:border-b-0 md:border-r md:py-3">
          {WORKSPACES.map(([slug, label]) => (
            <NavLink
              key={slug}
              to={`/operations/${operation.id}/${slug}`}
              className={navLink}
            >
              {label}
            </NavLink>
          ))}
          <DiscoveryLink operationId={operation.id} waiting={waiting} />
        </nav>
        <main className="relative min-h-0 min-w-0 overflow-auto">
          {value ? (
            <WorkspaceContext.Provider value={value}>
              <Suspense fallback={<div className="p-6"><Loading what="workspace" /></div>}>
                <Outlet />
              </Suspense>
              {alertsOpen && <AlertsDrawer onClose={() => setAlertsOpen(false)} />}
              {recording && <RecordDrawer request={recording} onClose={() => setRecording(null)} />}
            </WorkspaceContext.Provider>
          ) : (
            <div className="p-6">
              {error ? <ErrorNote error={error} retry={refresh} /> : <Loading what="infrastructure" />}
            </div>
          )}
        </main>
      </div>
    </RecorderContext.Provider>
  );
}
