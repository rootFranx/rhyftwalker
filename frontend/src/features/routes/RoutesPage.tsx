import { useMemo } from "react";
import { Link } from "react-router-dom";
import { useAlternatives, useReachability, useSinglePointsOfFailure } from "../../api/queries";
import type { RouteAlternative } from "../../api/types";
import { Empty, ErrorNote, Loading, StateGlyph } from "../../components/common";
import { HostPicker } from "../../components/form";
import { hostName, tunnelEnds, tunnelKind } from "../../graph/names";
import { STATE_COLOR } from "../../render/palette";
import { useRecorder } from "../../state/recorder";
import { useViewParams, useWorkspace, useWorkspacePath } from "../../state/workspace";

const LIMITS = [3, 5, 10, 20];

/** One route drawn as a line of stops, each leg styled by its tunnel's recorded state. */
function RouteLine({ route }: { route: RouteAlternative }) {
  const { hostById, tunnelById } = useWorkspace();
  return (
    <ol className="flex flex-wrap items-start gap-y-4">
      {route.nodes.map((id, index) => {
        const hop = route.hops[index];
        const tunnel = hop && tunnelById.get(hop.tunnel_id);
        return (
          <li key={id} className="flex items-start">
            <span className="border border-ivory/60 bg-void px-3 py-1.5">{hostName(hostById.get(id))}</span>
            {hop && (
              <span className="w-48 text-center text-xs">
                <span className="mt-4 block border-t-2" style={{ borderColor: STATE_COLOR[hop.state], borderStyle: hop.state === "unknown" ? "dashed" : "solid" }} />
                <span className="mt-1.5 flex items-center justify-center gap-1.5">
                  <StateGlyph state={hop.state} /> {hop.state}, cost {hop.cost}
                </span>
                <span className="muted font-mono">{tunnel ? tunnelKind(tunnel) : hop.tunnel_id}</span>
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function WeakPoints({ from, to }: { from: string; to: string | null }) {
  const { operation, hosts, hostById, tunnelById } = useWorkspace();
  const destinations = useMemo(
    () => (to ? [to] : hosts.map((h) => h.id).filter((id) => id !== from)),
    [from, to, hosts],
  );
  const spof = useSinglePointsOfFailure(operation.id, from, destinations);
  const name = (id: string) => hostName(hostById.get(id));
  if (spof.error) return <ErrorNote error={spof.error} />;
  if (!spof.data) return destinations.length ? <Loading what="weak points" /> : null;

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

  return (
    <>
      {rows.length === 0 && (
        <p>
          {unreachable.length === destinations.length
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
            {rows.map((row) => (
              <tr key={row.key} className="border-b border-blood/50 align-top">
                <td className="py-2.5 pr-6">
                  <span className="muted mr-2 text-xs">{row.kind}</span>
                  {row.name}
                </td>
                <td className="py-2.5">{row.lost.map(name).join(", ")}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {unreachable.length > 0 && !to && (
        <p className="muted mt-3">Already unreachable: {unreachable.map(name).join(", ")}</p>
      )}
    </>
  );
}

function Destinations({ from }: { from: string }) {
  const { operation, hosts, hostById } = useWorkspace();
  const [, update] = useViewParams();
  const reach = useReachability(operation.id, from);
  if (reach.error) return <ErrorNote error={reach.error} />;
  if (!reach.data) return <Loading what="reachable hosts" />;
  const reachable = reach.data.reachable_host_ids.filter((id) => id !== from);
  return (
    <section aria-labelledby="destinations-heading">
      <h3 id="destinations-heading" className="heading mb-3">
        {hostName(hostById.get(from))} reaches {reachable.length} of {hosts.length - 1} other hosts
      </h3>
      <ul className="flex flex-wrap gap-2">
        {reachable.map((id) => (
          <li key={id}>
            <button type="button" className="btn" onClick={() => update({ to: id, path: null })}>
              Trace to {hostName(hostById.get(id))}
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default function RoutesPage() {
  const { operation, hosts, hostById } = useWorkspace();
  const [params, update] = useViewParams();
  const open = useRecorder();
  const path = useWorkspacePath();
  const from = params.get("from");
  const to = params.get("to");
  const k = LIMITS.find((limit) => limit === Number(params.get("k"))) ?? 5;
  const routes = useAlternatives(operation.id, from, to, k);

  if (hosts.length < 2) {
    return (
      <div className="p-6 lg:p-10">
        <Empty title="Routes need at least two hosts">
          <p>Record both ends, and the tunnels between them, to trace a route.</p>
          <button type="button" className="btn btn-primary" onClick={() => open({ form: "host" })}>
            Record a host
          </button>
        </Empty>
      </div>
    );
  }

  return (
    <div>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3 border-b border-blood bg-surface px-6 py-5 text-base lg:px-10">
        <h2 className="sr-only">Route Intelligence</h2>
        <HostPicker label="From" value={from} exclude={to} placeholder="choose a start" onChange={(id) => update({ from: id, path: null })} />
        <button type="button" className="btn" disabled={!from && !to} onClick={() => update({ from: to, to: from, path: null })}>
          Swap
        </button>
        <HostPicker label="to" value={to} exclude={from} placeholder="everywhere" onChange={(id) => update({ to: id, path: null })} />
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
        {!from && <p className="muted">Choose where to start. Routes follow each tunnel in its recorded direction.</p>}
        {from && !to && <Destinations from={from} />}
        {from && to && (
          <section aria-labelledby="routes-heading">
            <h3 id="routes-heading" className="heading">
              {routes.data
                ? routes.data.reachable
                  ? `${routes.data.alternatives.length} ${routes.data.alternatives.length === 1 ? "route" : "routes"} from ${hostName(hostById.get(from))} to ${hostName(hostById.get(to))}`
                  : `No recorded route from ${hostName(hostById.get(from))} to ${hostName(hostById.get(to))}`
                : "Routes"}
            </h3>
            {routes.data?.reachable && (
              <p className="muted mt-1">
                Cheapest first. A connected leg costs 1, reachable 1.5, unknown 4. Disconnected tunnels are not used.
              </p>
            )}
            {routes.isPending && <Loading what="routes" />}
            {routes.error && <ErrorNote error={routes.error} />}
            <ol>
              {routes.data?.alternatives.map((route, index) => (
                <li key={route.nodes.join()} className="grid gap-x-8 gap-y-3 border-b border-blood/50 py-6 md:grid-cols-[7rem_minmax(0,1fr)]">
                  <div>
                    <p className="font-mono text-2xl">{route.total_cost}</p>
                    <p className="muted text-xs">
                      {route.hops.length} {route.hops.length === 1 ? "hop" : "hops"}
                    </p>
                    <Link className="link mt-2 inline-block text-xs" to={path("topology", { from, to, path: String(index) })}>
                      Show on topology
                    </Link>
                  </div>
                  <RouteLine route={route} />
                </li>
              ))}
            </ol>
          </section>
        )}
        {from && (
          <section aria-labelledby="weak-heading">
            <div className="mb-3 flex flex-wrap items-baseline justify-between gap-3">
              <h3 id="weak-heading" className="heading">
                Single points of failure
              </h3>
              <Link className="link" to={path("topology", { from, to, spof: "1" })}>
                Show on topology
              </Link>
            </div>
            <WeakPoints from={from} to={to} />
          </section>
        )}
      </div>
    </div>
  );
}
