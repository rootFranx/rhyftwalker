import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, useState } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { ApiError } from "./api/client";
import { AccessGate } from "./features/access/AccessGate";
import { OperationsPage } from "./features/operations/OperationsPage";
import { WorkspaceShell } from "./layouts/WorkspaceShell";

/** Canvas text is painted once and does not update when a web font arrives late. */
async function withCanvasFont<T>(page: Promise<T>): Promise<T> {
  await document.fonts?.load('12px "IBM Plex Mono"').catch(() => undefined);
  return page;
}

const OverviewPage = lazy(() => import("./features/overview/OverviewPage"));
const TopologyPage = lazy(() => withCanvasFont(import("./features/topology/TopologyPage")));
const HostsPage = lazy(() => import("./features/hosts/HostsPage"));
const TunnelsPage = lazy(() => import("./features/tunnels/TunnelsPage"));
const RoutesPage = lazy(() => import("./features/routes/RoutesPage"));
const DependenciesPage = lazy(() => withCanvasFont(import("./features/dependencies/DependenciesPage")));
const DiscoveryPage = lazy(() => import("./features/discovery/DiscoveryPage"));
const ReportPage = lazy(() => import("./features/report/ReportPage"));
const EventsPage = lazy(() => import("./features/events/EventsPage"));

const createClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 5_000,
        // An answer such as 404 will not change on retry; a dropped connection might.
        retry: (failures, error) =>
          failures < 2 && !(error instanceof ApiError && error.status !== null && error.status < 500),
      },
    },
  });

export default function App() {
  const [client] = useState(createClient);
  return (
    <QueryClientProvider client={client}>
      <AccessGate>
        <Routes>
          <Route path="/" element={<OperationsPage />} />
          <Route path="/operations/:operationId" element={<WorkspaceShell />}>
            <Route index element={<Navigate to="overview" replace />} />
            <Route path="overview" element={<OverviewPage />} />
            <Route path="topology" element={<TopologyPage />} />
            <Route path="hosts" element={<HostsPage />} />
            <Route path="tunnels" element={<TunnelsPage />} />
            <Route path="routes" element={<RoutesPage />} />
            <Route path="dependencies" element={<DependenciesPage />} />
            <Route path="events" element={<EventsPage />} />
            <Route path="discovery" element={<DiscoveryPage />} />
            <Route path="report" element={<ReportPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </AccessGate>
    </QueryClientProvider>
  );
}
