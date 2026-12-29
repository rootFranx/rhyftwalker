import { useState } from "react";
import { Link } from "react-router-dom";
import { useReach } from "../../api/analysis";
import type { Host, HostRole, Tunnel } from "../../api/types";
import { Empty, ErrorNote, Fact, Facts, StateMark, Time } from "../../components/common";
import { HowKnown, LastSeen, TrustMark } from "../../components/trust";
import { hostName, networkName, tunnelEnds, tunnelKind } from "../../graph/names";
import { StandingMark, useStanding } from "../engagement/scope";
import { Disputes, EvidenceList, ReviewBar } from "../evidence/Evidence";
import { Notes } from "../evidence/Notes";
import { OpenPorts } from "../evidence/Ports";
import { RemoveButton } from "../record/RemoveRecord";
import { countOf, ReachGroups } from "../routes/reach";
import { Inventory } from "./Inventory";
import { useRecorder } from "../../state/recorder";
import { useSelection, useWorkspace, useWorkspacePath } from "../../state/workspace";

const ROLE_GROUPS: [HostRole, string][] = [
  ["operator", "Operators"],
  ["pivot", "Pivots"],
  ["target", "Targets"],
  ["unknown", "Role unknown"],
];

function TunnelList({ title, tunnels, end }: { title: string; tunnels: Tunnel[]; end: "source_host_id" | "target_host_id" }) {
  const { hostById } = useWorkspace();
  const path = useWorkspacePath();
  return (
    <div>
      <h3 className="mb-2 font-medium">{title}</h3>
      {tunnels.length === 0 && <p className="muted">None recorded.</p>}
      <ul>
        {tunnels.map((tunnel) => {
          const other = tunnel[end];
          return (
            <li key={tunnel.id} className="border-b border-blood/50 py-2">
              <Link className="link" to={path("tunnels", { sel: `tunnel:${tunnel.id}` })}>
                {other ? hostName(hostById.get(other)) : "listener, no target"}
              </Link>
              <div className="mt-0.5 flex flex-wrap gap-x-4 text-xs">
                <StateMark state={tunnel.state} />
                <span className="muted font-mono">{tunnelKind(tunnel)}</span>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

function TunnelLink({ id }: { id: string }) {
  const { tunnelById, hostById } = useWorkspace();
  const path = useWorkspacePath();
  const tunnel = tunnelById.get(id);
  return (
    <Link className="link font-sans" to={path("tunnels", { sel: `tunnel:${id}` })}>
      {tunnel ? tunnelEnds(tunnel, hostById) : "a tunnel"}
    </Link>
  );
}

function Dossier({ host }: { host: Host }) {
  const { hosts, interfaces, networkById, tunnels, routes } = useWorkspace();
  const open = useRecorder();
  const path = useWorkspacePath();
  const [, select] = useSelection();
  const reach = useReach(host.id);
  const standing = useStanding("hosts", host.id);
  const others = reach.data?.hosts.filter((item) => item.id !== host.id) ?? [];
  const own = interfaces.filter((item) => item.host_id === host.id);
  const table = routes.filter((route) => route.host_id === host.id);

  return (
    <article className="max-w-4xl space-y-9 p-6 lg:p-10">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0">
          <h2 className="break-words text-3xl font-medium tracking-tight">{hostName(host)}</h2>
          <p className="muted mt-1">
            {host.primary_role === "unknown" ? "Role not established" : host.primary_role}
            {!host.hostname && host.observed_name && ". Hostname not identified"}
          </p>
          <p className="mt-2 flex flex-wrap items-center gap-3">
            <TrustMark record={host} />
            {host.is_important && <span className="border border-gold px-2 py-0.5 text-xs text-gold">Important</span>}
            <StandingMark standing={standing} />
          </p>
        </div>
        <div className="flex gap-2">
          <button type="button" className="btn" onClick={() => open({ form: "host-edit", id: host.id })}>
            Edit
          </button>
          <Link className="btn" to={path("topology", { sel: `host:${host.id}` })}>
            Show on topology
          </Link>
          <RemoveButton type="host" id={host.id} record={host} />
        </div>
      </header>
      <ReviewBar item={{ type: "host", id: host.id }} record={host} />
      <Disputes id={host.id} />

      <div className="grid gap-8 sm:grid-cols-2">
        <section aria-labelledby="ports-heading">
          <h3 id="ports-heading" className="mb-2 font-medium">
            Open ports
          </h3>
          <OpenPorts hostId={host.id} />
        </section>
        <section aria-labelledby="notes-heading">
          <h3 id="notes-heading" className="mb-2 font-medium">
            Notes
          </h3>
          <Notes type="host" id={host.id} />
        </section>
      </div>

      <section aria-labelledby="interfaces-heading">
        <div className="mb-2 flex items-center justify-between">
          <h3 id="interfaces-heading" className="font-medium">
            Interfaces
          </h3>
          <button type="button" className="btn" onClick={() => open({ form: "interface", values: { host_id: host.id } })}>
            Add interface
          </button>
        </div>
        {own.length === 0 ? (
          <p className="muted">None recorded. Interfaces place a host on its networks.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="muted border-b border-blood text-xs">
                <tr>
                  <th className="py-2 pr-6 font-normal">Address</th>
                  <th className="py-2 pr-6 font-normal">Name</th>
                  <th className="py-2 pr-6 font-normal">MAC</th>
                  <th className="py-2 pr-6 font-normal">Network</th>
                  <th className="py-2 pr-6 font-normal">Record</th>
                  <th className="py-2 pr-6 font-normal">Last seen</th>
                  <th className="py-2 font-normal">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {own.map((item) => {
                  const network = item.network_id ? networkById.get(item.network_id) : undefined;
                  return (
                    <tr key={item.id} className="border-b border-blood/50">
                      <td className="py-2 pr-6 font-mono">{item.ip_address}</td>
                      <td className="py-2 pr-6 font-mono">{item.interface_name ?? <span className="muted">not recorded</span>}</td>
                      <td className="py-2 pr-6 font-mono">{item.mac_address ?? <span className="muted">not recorded</span>}</td>
                      <td className="py-2 pr-6">
                        {network ? (
                          <Link className="link" to={path("topology", { sel: `network:${network.id}` })}>
                            {networkName(network)}
                          </Link>
                        ) : (
                          <span className="muted">not placed</span>
                        )}
                      </td>
                      <td className="py-2 pr-6">
                        <TrustMark record={item} />
                      </td>
                      <td className="py-2 pr-6">
                        <LastSeen record={item} />
                      </td>
                      <td className="whitespace-nowrap py-1 text-right">
                        <button type="button" className="btn btn-quiet" aria-label={`Edit ${item.ip_address}`} onClick={() => open({ form: "interface-edit", id: item.id })}>
                          Edit
                        </button>
                        <RemoveButton type="interface" id={item.id} record={item} quiet label={`Remove ${item.ip_address}`} />
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-labelledby="routes-heading">
        <div className="flex items-center justify-between">
          <h3 id="routes-heading" className="font-medium">
            Routing table
          </h3>
          <button type="button" className="btn" onClick={() => open({ form: "route", values: { host_id: host.id } })}>
            Add route
          </button>
        </div>
        <p className="muted mb-2 mt-1">Where this host is configured to send traffic. An entry does not show that anything answers.</p>
        {table.length === 0 ? (
          <p className="muted">None recorded.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left">
              <thead className="muted border-b border-blood text-xs">
                <tr>
                  {["Destination", "Goes to", "Interface", "Metric", "Record", "Last seen"].map((name) => (
                    <th key={name} className="py-2 pr-6 font-normal">
                      {name}
                    </th>
                  ))}
                  <th className="py-2 font-normal">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {table.map((route) => (
                  <tr key={route.id} className="border-b border-blood/50">
                    <td className="py-2 pr-6 font-mono">
                      <Link className="link" to={path("topology", { sel: `route:${route.id}` })}>
                        {route.destination}
                      </Link>
                      {route.protocol && <span className="muted ml-2 text-xs">{route.protocol} only</span>}
                    </td>
                    <td className="py-2 pr-6 font-mono">
                      {route.gateway ?? (route.tunnel_id ? <TunnelLink id={route.tunnel_id} /> : <span className="muted">direct</span>)}
                    </td>
                    <td className="py-2 pr-6 font-mono">{route.interface_name ?? <span className="muted">not recorded</span>}</td>
                    <td className="py-2 pr-6 font-mono">{route.metric ?? <span className="muted">none</span>}</td>
                    <td className="py-2 pr-6">
                      <TrustMark record={route} />
                    </td>
                    <td className="py-2 pr-6">
                      <LastSeen record={route} />
                    </td>
                    <td className="whitespace-nowrap py-1 text-right">
                      <button type="button" className="btn btn-quiet" aria-label={`Edit the route to ${route.destination}`} onClick={() => open({ form: "route-edit", id: route.id })}>
                        Edit
                      </button>
                      <RemoveButton type="route" id={route.id} record={route} quiet label={`Remove the route to ${route.destination}`} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      <section aria-label="Tunnels" className="grid gap-8 sm:grid-cols-2">
        <TunnelList title="Tunnels arriving from" end="source_host_id" tunnels={tunnels.filter((t) => t.target_host_id === host.id)} />
        <TunnelList title="Tunnels leading to" end="target_host_id" tunnels={tunnels.filter((t) => t.source_host_id === host.id)} />
      </section>

      <section aria-labelledby="reaches-heading">
        <h3 id="reaches-heading" className="mb-2 font-medium">
          {reach.data ? `Complete routes to ${countOf(others, "reachable")} of ${others.length} other hosts` : "Routes to other hosts"}
        </h3>
        {reach.error && <ErrorNote error={reach.error} />}
        <ReachGroups items={others} onOpen={(id) => select({ type: "host", id })} />
        {hosts.length > 1 && (
          <Link className="link mt-3 inline-block" to={path("routes", { from: host.id })}>
            Analyse routes from here
          </Link>
        )}
      </section>

      <section aria-labelledby="evidence-heading">
        <h3 id="evidence-heading" className="mb-2 font-medium">
          What sources report
        </h3>
        <EvidenceList id={host.id} />
      </section>

      <Facts>
        <Fact name="Known">
          <HowKnown record={host} />
        </Fact>
        <Fact name="Recorded">
          <Time value={host.created_at} age />
        </Fact>
        <Fact name="Updated">
          <Time value={host.updated_at} age />
        </Fact>
        <Fact name="ID">
          <span className="break-all font-mono text-xs">{host.id}</span>
        </Fact>
      </Facts>
    </article>
  );
}

export default function HostsPage() {
  const { hosts, interfaces, hostById } = useWorkspace();
  const [selection, select] = useSelection();
  const [query, setQuery] = useState("");
  const path = useWorkspacePath();
  const open = useRecorder();

  if (hosts.length === 0) {
    return (
      <div className="p-6 lg:p-10">
        <Empty title="No hosts recorded">
          <div className="flex gap-3">
            <button type="button" className="btn btn-primary" onClick={() => open({ form: "host" })}>
              Record a host
            </button>
            <Link className="btn" to={path("discovery", { tab: "interfaces" })}>
              Collect from a machine
            </Link>
          </div>
        </Empty>
      </div>
    );
  }

  const needle = query.trim().toLowerCase();
  const addresses = (id: string) => interfaces.filter((i) => i.host_id === id).map((i) => i.ip_address);
  const matching = hosts.filter((host) =>
    [hostName(host), ...addresses(host.id)].some((value) => value.toLowerCase().includes(needle)),
  );
  const selected = selection?.type === "host" ? hostById.get(selection.id) : undefined;

  return (
    <div className="grid h-full grid-rows-[minmax(10rem,35%)_minmax(0,1fr)] lg:grid-cols-[18rem_minmax(0,1fr)] lg:grid-rows-1">
      <div className="overflow-y-auto border-b border-blood lg:border-b-0 lg:border-r">
        <div className="sticky top-0 bg-void p-4">
          <input type="search" aria-label="Filter hosts by name or address" placeholder="Name or address" className="field" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        {matching.length === 0 && <p className="muted px-4">No host matches.</p>}
        {ROLE_GROUPS.map(([role, title]) => {
          const group = matching.filter((host) => host.primary_role === role);
          return (
            group.length > 0 && (
              <section key={role} className="mb-5">
                <h3 className="muted px-4 pb-1 text-xs">
                  {title} ({group.length})
                </h3>
                <ul>
                  {group.map((host) => (
                    <li key={host.id}>
                      <button
                        type="button"
                        aria-current={host.id === selected?.id || undefined}
                        onClick={() => select({ type: "host", id: host.id })}
                        className={`block w-full border-l-2 px-4 py-2 text-left hover:text-gold ${
                          host.id === selected?.id ? "border-gold bg-blood/40" : "border-transparent hover:bg-surface"
                        }`}
                      >
                        <span className="flex items-baseline justify-between gap-2">
                          <span className="truncate">{hostName(host)}</span>
                          {host.is_important && <span className="ml-auto shrink-0 text-xs text-gold">important</span>}
                          {(host.review_status === "discovered" || host.is_stale) && (
                            <span className="muted shrink-0 text-xs">{host.review_status === "discovered" ? "to review" : "stale"}</span>
                          )}
                        </span>
                        <span className="muted block truncate font-mono text-xs">
                          {addresses(host.id).join(", ") || "no address"}
                        </span>
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )
          );
        })}
      </div>
      <div className="min-w-0 overflow-y-auto">
        {selected ? (
          <Dossier key={selected.id} host={selected} />
        ) : (
          <Inventory hosts={matching} />
        )}
      </div>
    </div>
  );
}
