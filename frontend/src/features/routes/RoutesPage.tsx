import { useState } from "react";
import { Link } from "react-router-dom";
import { useReach, useTrace, useWeakPoints } from "../../api/analysis";
import type { ExplainedRoute, Interpretation, Outcome, ReachItem } from "../../api/types";
import { Empty, ErrorNote, Loading } from "../../components/common";
import { HostPicker } from "../../components/form";
import { hostName, networkName, placeName, tunnelEnds, tunnelKind } from "../../graph/names";
import { useRecorder } from "../../state/recorder";
import { useViewParams, useWorkspace, useWorkspacePath } from "../../state/workspace";
import { OUTCOME, OutcomeMark, outcomeName, Reasons, RouteLine, Standing, Steps } from "./parts";

const LIMITS = [3, 5, 10, 20];
const OUTCOMES = Object.keys(OUTCOME) as Outcome[];
const ROWS = 100;

function WeakPoints({ from, to }: { from: string; to: string | null }) {
  const { hosts, hostById, tunnelById } = useWorkspace();
  const spof = useWeakPoints(from, to);
  const name = (id: string) => hostName(hostById.get(id));
  if (spof.error) return <ErrorNote error={spof.error} />;
  if (!spof.data) return <Loading what="weak points" />;

  const rows = [
    ...spof.data.single_point_of_failure_hosts.map((item) => ({
      key: item.host_id,
      kind: "Host",
      name: name(item.host_id),
      lost: item.affected_destination_host_ids,
    })),
    ...spof.data.single_point_of_failure_tunnels.map((item) => {
      const tunnel = tunnelById.get(item.tunnel_id);
      return {
        key: item.tunnel_id,
        kind: "Tunnel",
        name: tunnel ? `${tunnelEnds(tunnel, hostById)}, ${tunnelKind(tunnel)}` : item.tunnel_id,
        lost: item.affected_destination_host_ids,
      };
    }),
  ].sort((a, b) => b.lost.length - a.lost.length);
  const unreachable = spof.data.already_unreachable_destination_host_ids;
  const list = (ids: string[]) =>
    ids.slice(0, 12).map(name).join(", ") + (ids.length > 12 ? ` and ${ids.length - 12} more` : "");

  return (
    <>
      {rows.length === 0 && (
        <p>
          {unreachable.length === (to ? 1 : hosts.length - 1)
            ? "Nothing to assess: there is no route to lose."
            : "No single host or tunnel failure cuts this off."}
        </p>
      )}
      {rows.length > 0 && (
        <table className="w-full text-left">
          <thead className="muted border-b border-blood text-xs">
            <tr>
              <th className="py-2 pr-6 font-normal">If this fails</th>
              <th className="py-2 font-normal">You lose</th>
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, ROWS).map((row) => (
              <tr key={row.key} className="border-b border-blood/50 align-top">
                <td className="py-2.5 pr-6">
                  <span className="muted mr-2 text-xs">{row.kind}</span>
                  {row.name}
                </td>
                <td className="py-2.5">{list(row.lost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {unreachable.length > 0 && !to && <p className="muted mt-3">Already unreachable: {list(unreachable)}</p>}
    </>
  );
}

function Destinations({ from }: { from: string }) {
  const { hostById, networkById, tunnelById } = useWorkspace();
  const [, update] = useViewParams();
  const [query, setQuery] = useState("");
  const [only, setOnly] = useState<Outcome | null>(null);
  const [all, setAll] = useState(false);
  const reach = useReach(from);
  if (reach.error) return <ErrorNote error={reach.error} />;
  if (!reach.data) return <Loading what="reachable destinations" />;

  const row = (item: ReachItem, kind: "Host" | "Network", name: string, to: string) => ({ item, kind, name, to });
  const rows = [
    ...reach.data.networks.map((item) => {
      const network = networkById.get(item.id);
      return row(item, "Network", network ? networkName(network) : item.id, `network:${item.id}`);
    }),
    ...reach.data.hosts.map((item) => row(item, "Host", hostName(hostById.get(item.id)), item.id)),
  ].filter(({ to }) => to !== from);
  const others = rows.filter((r) => r.kind === "Host");
  const complete = others.filter(({ item }) => item.outcome === "reachable");
  const needle = query.trim().toLowerCase();
  const shown = rows
    .filter((r) => (!only || r.item.outcome === only) && r.name.toLowerCase().includes(needle))
    .sort((a, b) => OUTCOMES.indexOf(a.item.outcome) - OUTCOMES.indexOf(b.item.outcome));
  const via = (item: ReachItem) =>
    item.tunnel_ids
      .map((id) => tunnelById.get(id))
      .map((tunnel) => (tunnel ? tunnelEnds(tunnel, hostById) : "a tunnel"))
      .join(", then ");

  return (
    <section aria-labelledby="destinations-heading">
      <h3 id="destinations-heading" className="heading mb-3">
        {placeName(from, hostById, networkById)} has complete routes to {complete.length} of {others.length} {from.startsWith("network:") ? "hosts" : "other hosts"}
      </h3>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <input type="search" aria-label="Filter destinations" placeholder="Filter by name or range" className="field w-56" value={query} onChange={(e) => setQuery(e.target.value)} />
        {OUTCOMES.map((outcome) => {
          const count = rows.filter((r) => r.item.outcome === outcome).length;
          return (
            count > 0 && (
              <button key={outcome} type="button" aria-pressed={only === outcome} className={`btn ${only === outcome ? "border-gold" : ""}`} onClick={() => setOnly(only === outcome ? null : outcome)}>
                <OutcomeMark outcome={outcome} label={`${OUTCOME[outcome]} ${count}`} />
              </button>
            )
          );
        })}
      </div>
      <div className="overflow-x-auto">
        <table className="w-full text-left">
          <thead className="muted border-b border-blood text-xs">
            <tr>
              <th className="py-2 pr-6 font-normal">Destination</th>
              <th className="py-2 pr-6 font-normal">Result</th>
              <th className="py-2 pr-6 font-normal">Through</th>
              <th className="py-2 font-normal">Weakest evidence</th>
            </tr>
          </thead>
          <tbody>
            {shown.slice(0, all ? undefined : ROWS).map(({ item, kind, name, to }) => (
              <tr key={to} className="border-b border-blood/50 align-top">
                <td className="py-2.5 pr-6">
                  <span className="muted mr-2 text-xs">{kind}</span>
                  <button type="button" className="link text-left" aria-label={`Trace to ${name}`} onClick={() => update({ to, path: null, as: null })}>
                    {name}
                  </button>
                </td>
                <td className="py-2.5 pr-6">
                  <OutcomeMark outcome={item.outcome} label={outcomeName(item.outcome, item.certain)} />
                  {item.ports.length > 0 && <span className="ml-2 font-mono text-xs">{item.ports.join(", ")}</span>}
                </td>
                <td className="py-2.5 pr-6">{item.outcome === "unreachable" ? "" : via(item) || <span className="muted">no tunnel</span>}</td>
                <td className="muted py-2.5 text-xs">{item.basis && item.freshness && <Standing of={{ basis: item.basis, freshness: item.freshness, as_of: item.as_of }} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {shown.length === 0 && <p className="muted py-3">Nothing matches.</p>}
      {!all && shown.length > ROWS && (
        <button type="button" className="btn mt-3" onClick={() => setAll(true)}>
          Show all {shown.length}
        </button>
      )}
    </section>
  );
}

function RouteItem({ route, title, open, link }: { route: ExplainedRoute; title: string; open: boolean; link: string }) {
  return (
    <li className="space-y-4 border-b border-blood/50 py-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <p className="flex flex-wrap items-baseline gap-x-5 gap-y-1">
          <span className="font-medium">{title}</span>
          <OutcomeMark outcome={route.outcome} label={outcomeName(route.outcome, !route.steps.some((step) => step.doubts.length > 0))} />
          <span>{route.carries}</span>
        </p>
        <Link className="link" to={link}>
          Show on topology
        </Link>
      </div>
      <RouteLine route={route} />
      {route.steps.length > 0 && (
        <details open={open}>
          <summary className="cursor-pointer hover:text-gold">
            {route.steps.length} {route.steps.length === 1 ? "step" : "steps"}, <span className="muted">weakest evidence <Standing of={route} /></span>
          </summary>
          <div className="mt-4">
            <Steps route={route} />
          </div>
        </details>
      )}
    </li>
  );
}

/** One meaning of the destination, with every way there or why there is none. */
function Meaning({ found, index, several }: { found: Interpretation; index: number; several: boolean }) {
  const [params] = useViewParams();
  const path = useWorkspacePath();
  const link = (route: string) =>
    path("topology", {
      from: params.get("from"), to: params.get("to"), port: params.get("port"), protocol: params.get("protocol"),
      as: index ? String(index) : null, path: route,
    });
  return (
    <section aria-label={found.label} className={several ? "border-t border-blood pt-6" : ""}>
      {several && <h4 className="mb-2 font-medium">{found.label}</h4>}
      <p className="flex flex-wrap items-baseline gap-x-4 gap-y-1 leading-relaxed">
        <OutcomeMark outcome={found.outcome} />
        {found.outcome !== "unreachable" && <span>{found.summary}</span>}
      </p>
      {found.reasons.length > 0 && (
        <div className="mt-4 max-w-3xl">
          <Reasons reasons={found.reasons} />
        </div>
      )}
      <ol>
        {found.routes.map((route, n) => (
          <RouteItem key={route.key} route={route} title={`Route ${n + 1}`} open={n === 0} link={link(String(n))} />
        ))}
      </ol>
      {found.unavailable.length > 0 && (
        <details className="mt-5" open={found.outcome === "unreachable"}>
          <summary className="cursor-pointer hover:text-gold">
            {found.unavailable.length} {found.unavailable.length === 1 ? "route is" : "routes are"} blocked
          </summary>
          <ol>
            {found.unavailable.map((route, n) => (
              <RouteItem key={route.key} route={route} title={`Blocked ${n + 1}`} open={false} link={link(`x${n}`)} />
            ))}
          </ol>
        </details>
      )}
    </section>
  );
}

/** Takes what an operator has at hand: a name, an address or a range, with a port if it matters. */
function Find({ typed }: { typed: string }) {
  const [params, update] = useViewParams();
  return (
    <form
      className="flex flex-wrap items-center gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        const form = new FormData(event.currentTarget);
        const value = (name: string) => String(form.get(name) ?? "").trim() || null;
        const port = value("port");
        update({ to: value("destination") ?? params.get("to"), port, protocol: port && value("protocol") === "udp" ? "udp" : null, path: null, as: null });
      }}
    >
      <input name="destination" type="search" aria-label="Destination by name, address or range" placeholder="Name, address or range" className="field w-52" maxLength={255} defaultValue={typed} />
      <input name="port" type="number" min={1} max={65535} aria-label="Port" placeholder="any port" className="field w-24" defaultValue={params.get("port") ?? ""} />
      <select name="protocol" aria-label="Protocol" className="field w-auto" defaultValue={params.get("protocol") ?? "tcp"}>
        <option value="tcp">tcp</option>
        <option value="udp">udp</option>
      </select>
      <button type="submit" className="btn btn-primary">
        Trace
      </button>
    </form>
  );
}

/** The hosts routes usually start from, one click away. */
function Starts({ onChoose }: { onChoose: (id: string) => void }) {
  const { hosts, interfaces, tunnels } = useWorkspace();
  const likely = [...hosts.filter((host) => host.primary_role === "operator"), ...hosts.filter((host) => host.primary_role === "pivot")].slice(0, 8);
  if (likely.length === 0) return null;
  return (
    <ul className="grid gap-3 sm:grid-cols-2" aria-label="Likely starts">
      {likely.map((host) => {
        const out = tunnels.filter((tunnel) => tunnel.source_host_id === host.id).length;
        const addresses = interfaces.filter((item) => item.host_id === host.id).map((item) => item.ip_address);
        return (
          <li key={host.id}>
            <button type="button" className="card-button" onClick={() => onChoose(host.id)}>
              <span className="flex items-baseline justify-between gap-4">
                <span className="truncate font-medium">From {hostName(host)}</span>
                <span className="muted text-xs">{host.primary_role}</span>
              </span>
              <span className="muted block truncate text-xs">
                {out} {out === 1 ? "tunnel" : "tunnels"} out{addresses.length > 0 && <span className="font-mono">, {addresses.join(", ")}</span>}
              </span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

export default function RoutesPage() {
  const { hosts, networks, hostById, networkById } = useWorkspace();
  const [params, update] = useViewParams();
  const open = useRecorder();
  const path = useWorkspacePath();
  const from = params.get("from");
  const to = params.get("to");
  const port = Number(params.get("port")) || undefined;
  const protocol = params.get("protocol") === "udp" ? ("udp" as const) : undefined;
  const k = LIMITS.find((limit) => limit === Number(params.get("k"))) ?? 5;
  const trace = useTrace(from, to, { k, port, protocol });

  if (hosts.length === 0 || hosts.length + networks.length < 2) {
    return (
      <div className="p-6 lg:p-10">
        <Empty title="Routes need at least two hosts">
          <p>Record both ends, the networks they are on, and the tunnels between them, to trace a route.</p>
          <button type="button" className="btn btn-primary" onClick={() => open({ form: "host" })}>
            Record a host
          </button>
        </Empty>
      </div>
    );
  }

  const name = (value: string) => placeName(value, hostById, networkById);
  const found = trace.data?.interpretations ?? [];
  const count = found.reduce((sum, item) => sum + item.routes.length, 0);
  const ends = from && to && `from ${name(from)} to ${name(to)}${port ? `, ${protocol ?? "tcp"}/${port}` : ""}`;
  const swappable = !to || hostById.has(to) || to.startsWith("network:");

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-b border-blood bg-surface px-6 py-5 text-base lg:px-10">
        <h2 className="sr-only">Route Intelligence</h2>
        <HostPicker label="From" value={from} exclude={to} networks placeholder="choose a start" onChange={(id) => update({ from: id, path: null, as: null })} />
        <button type="button" className="btn" disabled={(!from && !to) || !swappable} onClick={() => update({ from: to, to: from, path: null, as: null })}>
          Swap
        </button>
        <HostPicker label="to" value={to} exclude={from} networks placeholder="everywhere" onChange={(id) => update({ to: id, path: null, as: null })} />
        <Find key={`${to} ${port} ${protocol}`} typed={swappable ? "" : (to ?? "")} />
        <label className="flex items-center gap-2">
          <span className="muted">up to</span>
          <select className="field w-auto" value={k} onChange={(e) => update({ k: e.target.value })}>
            {LIMITS.map((limit) => (
              <option key={limit} value={limit}>
                {limit} routes
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="max-w-6xl space-y-12 p-6 lg:p-10">
        {!from && (
          <div className="max-w-3xl space-y-6">
            <p className="muted leading-relaxed">
              Choose where to start. Routes follow recorded networks, routing tables and tunnels, and only as far as each can carry.
            </p>
            <Starts onChoose={(id) => update({ from: id, path: null, as: null })} />
          </div>
        )}
        {from && !to && <Destinations key={from} from={from} />}
        {from && to && from !== to && (
          <section aria-labelledby="routes-heading">
            <h3 id="routes-heading" className="heading">
              {trace.data ? (count ? `${count} ${count === 1 ? "route" : "routes"} ${ends}` : `No recorded route ${ends}`) : "Routes"}
            </h3>
            <p className="muted mb-5 mt-1">Worked out from the records, best first. Nothing was sent to test it.</p>
            {trace.isPending && <Loading what="routes" />}
            {trace.error && <ErrorNote error={trace.error} />}
            {trace.data?.detail && <p>{trace.data.detail}</p>}
            {trace.data?.ambiguous && (
              <p role="status" className="mb-6 max-w-3xl border-l-2 border-gold py-1 pl-3 leading-relaxed">
                {name(to)} fits {found.length} records, and nothing says which one is meant. Each is answered separately.
              </p>
            )}
            <div className="space-y-8">
              {found.map((item, index) => (
                <Meaning key={`${index} ${item.label}`} found={item} index={index} several={found.length > 1} />
              ))}
            </div>
          </section>
        )}
        {from && hostById.has(from) && (!to || hostById.has(to)) && (
          <section aria-labelledby="weak-heading">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-3">
              <h3 id="weak-heading" className="heading">
                Single points of failure
              </h3>
              <Link className="link" to={path("topology", { from, to, spof: "1" })}>
                Show weak points on topology
              </Link>
            </div>
            <WeakPoints from={from} to={to} />
          </section>
        )}
      </div>
    </div>
  );
}
