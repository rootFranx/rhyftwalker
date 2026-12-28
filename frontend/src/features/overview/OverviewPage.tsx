import { useMemo, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { isActive, useEvents, useJobs } from "../../api/queries";
import { useReach, useWeakPoints } from "../../api/analysis";
import type { TunnelState } from "../../api/types";
import { Empty, ErrorNote, StateGlyph, StateMark, Time } from "../../components/common";
import { HostPicker } from "../../components/form";
import { hostName, tunnelEnds, tunnelKind } from "../../graph/names";
import { STATE_COLOR } from "../../render/palette";
import { IntegrationMark } from "../discovery/ToolsPanel";
import { useRecorder } from "../../state/recorder";
import { useViewParams, useWorkspace, useWorkspacePath } from "../../state/workspace";
import { describeEvent, namesInLog } from "../events/describe";

const STATES: TunnelState[] = ["connected", "reachable", "unknown", "disconnected"];
const plural = (count: number, noun: string, many = `${noun}s`) => `${count} ${count === 1 ? noun : many}`;

function StateBand() {
  const { tunnels } = useWorkspace();
  const path = useWorkspacePath();
  const counts = STATES.map((state) => ({
    state,
    count: tunnels.filter((tunnel) => tunnel.state === state).length,
  }));
  return (
    <section aria-labelledby="states-heading" className="space-y-3">
      <h2 id="states-heading" className="sr-only">
        Tunnel states
      </h2>
      <div className="flex h-3 gap-px" aria-hidden="true">
        {counts.map(
          ({ state, count }) =>
            count > 0 && <div key={state} style={{ flexGrow: count, backgroundColor: STATE_COLOR[state] }} />,
        )}
      </div>
      <ul className="flex flex-wrap gap-x-8 gap-y-2">
        {counts.map(({ state, count }) => (
          <li key={state}>
            <Link to={path("tunnels", { state })} className="flex items-baseline gap-2 hover:text-gold">
              <span className="font-mono text-2xl">{count}</span>
              <StateMark state={state} />
            </Link>
          </li>
        ))}
      </ul>
    </section>
  );
}

function Attention() {
  const { tunnels, hosts, hostById, integrations } = useWorkspace();
  const path = useWorkspacePath();
  const items: { key: string; to: string; mark: ReactNode; title: string; reason: ReactNode }[] = [];
  for (const item of integrations.filter((i) => i.last_error)) {
    items.push({
      key: item.id,
      to: path("discovery", { tab: "tools" }),
      mark: <span className="block size-3 bg-crimson" aria-hidden="true" />,
      title: `${item.name} is not answering`,
      reason: item.last_error,
    });
  }
  for (const state of ["disconnected", "unknown"] as const) {
    for (const tunnel of tunnels.filter((t) => t.state === state)) {
      items.push({
        key: tunnel.id,
        to: path("tunnels", { sel: `tunnel:${tunnel.id}` }),
        mark: <StateGlyph state={state} />,
        title: tunnelEnds(tunnel, hostById),
        reason: (
          <>
            <span className="font-mono text-xs">{tunnelKind(tunnel)}</span>{" "}
            {tunnel.state_updated_at ? (
              <>reported {state} <Time value={tunnel.state_updated_at} age /></>
            ) : (
              "has never been reported on"
            )}
          </>
        ),
      });
    }
  }
  const connected = new Set(tunnels.flatMap((t) => [t.source_host_id, t.target_host_id]));
  for (const host of hosts.filter((h) => !connected.has(h.id))) {
    items.push({
      key: host.id,
      to: path("hosts", { sel: `host:${host.id}` }),
      mark: <span className="block size-3 border border-ivory/60" aria-hidden="true" />,
      title: hostName(host),
      reason: "has no recorded tunnel in or out",
    });
  }
  return (
    <section aria-labelledby="attention-heading">
      <h2 id="attention-heading" className="heading mb-1">
        Needs attention
      </h2>
      {items.length === 0 && <p className="muted py-3">Every tunnel is up and every host has a tunnel.</p>}
      <ul>
        {items.slice(0, 12).map((item) => (
          <li key={item.key} className="border-b border-blood/50">
            <Link to={item.to} className="group flex items-start gap-3 py-3">
              <span className="mt-1">{item.mark}</span>
              <span className="min-w-0">
                <span className="block group-hover:text-gold">{item.title}</span>
                <span className="muted">{item.reason}</span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
      {items.length > 12 && <p className="muted pt-3">And {items.length - 12} more.</p>}
    </section>
  );
}

function Vantage() {
  const { hosts, hostById, tunnelById } = useWorkspace();
  const [params, update] = useViewParams();
  const path = useWorkspacePath();
  const fallback = hosts.find((host) => host.primary_role === "operator") ?? hosts[0];
  const chosen = params.get("from");
  const from = chosen && hostById.has(chosen) ? chosen : fallback.id;
  const others = useMemo(() => hosts.map((h) => h.id).filter((id) => id !== from), [hosts, from]);
  const reach = useReach(from);
  const spof = useWeakPoints(from, null);

  const outcomes = new Map(reach.data?.hosts.map((item) => [item.id, item.outcome]));
  const cutOff = others.filter((id) => outcomes.get(id) === "unreachable");
  const count = (outcome: string) => others.filter((id) => outcomes.get(id) === outcome).length;
  const caveats = [
    count("uncertain") && `${count("uncertain")} not for certain`,
    count("port_only") && `${count("port_only")} on a single port`,
  ].filter(Boolean);
  const weakest = spof.data
    ? [
        ...spof.data.single_point_of_failure_hosts.map((item) => ({
          key: item.host_id,
          name: hostName(hostById.get(item.host_id)),
          lost: item.affected_destination_host_ids.length,
        })),
        ...spof.data.single_point_of_failure_tunnels.map((item) => {
          const tunnel = tunnelById.get(item.tunnel_id);
          return {
            key: item.tunnel_id,
            name: tunnel ? `Tunnel ${tunnelEnds(tunnel, hostById)}` : "Tunnel",
            lost: item.affected_destination_host_ids.length,
          };
        }),
      ].sort((a, b) => b.lost - a.lost)
    : [];
  const error = reach.error ?? spof.error;

  return (
    <section aria-labelledby="reach-heading" className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="reach-heading" className="heading">
          Reach
        </h2>
        <HostPicker label="from" value={from} placeholder="default" onChange={(id) => update({ from: id })} />
      </div>
      {error && <ErrorNote error={error} />}
      {reach.data && (
        <div>
          <p className="text-3xl font-medium tracking-tight">
            {others.length - cutOff.length} of {plural(others.length, "other host")}
          </p>
          <p className="muted mt-1">
            {others.length === 0
              ? "Record more hosts to see what this one reaches."
              : cutOff.length === 0
                ? "A route to every recorded host is on record."
                : "By recorded networks, routes and tunnels."}
            {caveats.length > 0 && ` Of these, ${caveats.join(" and ")}.`}
          </p>
          {cutOff.length > 0 && (
            <p className="mt-3 leading-relaxed">
              Cut off:{" "}
              {cutOff.slice(0, 8).map((id, index) => (
                <span key={id}>
                  {index > 0 && ", "}
                  <Link className="link" to={path("hosts", { sel: `host:${id}` })}>
                    {hostName(hostById.get(id))}
                  </Link>
                </span>
              ))}
              {cutOff.length > 8 && ` and ${cutOff.length - 8} more`}
            </p>
          )}
        </div>
      )}
      {spof.data && others.length > 0 && (
        <div className="space-y-2">
          <h3 className="font-medium">Lose one of these and you lose access</h3>
          {weakest.length === 0 ? (
            <p className="muted">No single failure cuts anything off.</p>
          ) : (
            <ol className="space-y-2">
              {weakest.slice(0, 6).map((item) => (
                <li key={item.key} className="flex items-baseline justify-between gap-4 border-b border-blood/50 pb-2">
                  <span className="min-w-0 break-words">{item.name}</span>
                  <span className="muted whitespace-nowrap">{plural(item.lost, "host")} lost</span>
                </li>
              ))}
            </ol>
          )}
          <Link className="link inline-block pt-1" to={path("topology", { from, spof: "1" })}>
            See them on the topology
          </Link>
        </div>
      )}
    </section>
  );
}

/** Where the records come from, and what still needs a decision. */
function Sources() {
  const { operation, hosts, networks, tunnels, integrations } = useWorkspace();
  const path = useWorkspacePath();
  const jobs = useJobs(operation.id);
  const records = [...hosts, ...networks, ...tunnels];
  const waiting = records.filter((record) => record.review_status === "discovered").length;
  const stale = records.filter((record) => record.is_stale).length;
  const running = jobs.data?.find(isActive);
  const last = jobs.data?.find((job) => !isActive(job));
  return (
    <section aria-labelledby="sources-heading" className="lg:col-span-2">
      <h2 id="sources-heading" className="heading mb-3">
        Discovery
      </h2>
      <dl className="grid gap-x-12 gap-y-5 sm:grid-cols-3">
        <div>
          <dt className="muted">Records</dt>
          <dd className="mt-1 space-y-1">
            <p>
              {waiting > 0 ? (
                <Link className="link" to={path("discovery")}>
                  {waiting} waiting for review
                </Link>
              ) : (
                "None waiting for review"
              )}
            </p>
            <p>{stale > 0 ? `${stale} stale, not seen by any source lately` : "None stale"}</p>
          </dd>
        </div>
        <div>
          <dt className="muted">Scans and collections</dt>
          <dd className="mt-1">
            {running ? (
              <Link className="link" to={path("discovery", { tab: running.kind === "remote" ? "scan" : "interfaces" })}>
                Running, {running.completed} of {running.total} addresses
              </Link>
            ) : last ? (
              <>
                Last one {last.status} <Time value={last.finished_at ?? last.created_at} age />
              </>
            ) : (
              <Link className="link" to={path("discovery", { tab: "scan" })}>
                None run yet
              </Link>
            )}
          </dd>
        </div>
        <div>
          <dt className="muted">Tunnel tools</dt>
          <dd className="mt-1 space-y-1">
            {integrations.length === 0 && (
              <Link className="link" to={path("discovery", { tab: "tools" })}>
                None connected
              </Link>
            )}
            {integrations.map((item) => (
              <p key={item.id} className="flex flex-wrap gap-x-3">
                {item.name} <IntegrationMark status={item.status} />
              </p>
            ))}
          </dd>
        </div>
      </dl>
    </section>
  );
}

function RecentEvents() {
  const workspace = useWorkspace();
  const path = useWorkspacePath();
  const events = useEvents(workspace.operation.id);
  const past = namesInLog(events.data?.pages[0] ?? []);
  return (
    <section aria-labelledby="recent-heading" className="lg:col-span-2">
      <h2 id="recent-heading" className="heading mb-2">
        Latest changes
      </h2>
      {events.error && <ErrorNote error={events.error} />}
      <ol>
        {events.data?.pages[0].slice(0, 6).map((event) => (
          <li key={event.id} className="grid gap-x-6 py-1.5 sm:grid-cols-[11rem_minmax(0,1fr)]">
            <Time value={event.occurred_at} />
            <span className="min-w-0 break-words">{describeEvent(event, workspace, past).summary}</span>
          </li>
        ))}
      </ol>
      <Link className="link mt-2 inline-block" to={path("events")}>
        All events
      </Link>
    </section>
  );
}

export default function OverviewPage() {
  const { hosts, networks, tunnels, dependencies } = useWorkspace();
  const open = useRecorder();
  const path = useWorkspacePath();
  if (hosts.length === 0) {
    return (
      <div className="p-6 lg:p-10">
        <Empty title="This operation has no hosts yet">
          <p>
            Record the machine you operate from, then the hosts you have reached and the tunnels between them.
            Reach, routes and weak points are worked out from there.
          </p>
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
  return (
    <div className="mx-auto grid max-w-6xl gap-x-16 gap-y-10 p-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,24rem)] lg:p-10">
      <div className="space-y-5 lg:col-span-2">
        <p className="text-lg">
          {plural(hosts.length, "host")}, {plural(networks.length, "network")},{" "}
          {plural(tunnels.length, "tunnel")} and {plural(dependencies.length, "dependency", "dependencies")} recorded
        </p>
        {tunnels.length > 0 && <StateBand />}
      </div>
      <Attention />
      <Vantage />
      <Sources />
      <RecentEvents />
    </div>
  );
}
