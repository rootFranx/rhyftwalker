import { Fragment } from "react";
import { Link } from "react-router-dom";
import type { Tunnel, TunnelState } from "../../api/types";
import { Empty, StateMark, Time } from "../../components/common";
import { hostName, tunnelKind } from "../../graph/names";
import { useRecorder } from "../../state/recorder";
import { useSelection, useViewParams, useWorkspace, useWorkspacePath } from "../../state/workspace";
import { TunnelFacts } from "../inspector/Inspector";

const STATES: TunnelState[] = ["connected", "reachable", "unknown", "disconnected"];

export default function TunnelsPage() {
  const { tunnels, hosts, hostById, dependencies } = useWorkspace();
  const [params, update] = useViewParams();
  const [selection, select] = useSelection();
  const open = useRecorder();
  const path = useWorkspacePath();
  const filter = params.get("state");
  const selectedId = selection?.type === "tunnel" ? selection.id : null;

  if (tunnels.length === 0) {
    return (
      <div className="p-6 lg:p-10">
        <Empty title="No tunnels recorded">
          <p>
            {hosts.length < 1
              ? "A tunnel starts at a host, so record at least one host first."
              : "Record each tunnel as you set it up, then report its state as you observe it."}
          </p>
          <button type="button" className="btn btn-primary" onClick={() => open({ form: hosts.length < 1 ? "host" : "tunnel" })}>
            {hosts.length < 1 ? "Record a host" : "Record a tunnel"}
          </button>
        </Empty>
      </div>
    );
  }

  // Tunnels between the same two machines sit together, whichever way they run.
  const groups = new Map<string, Tunnel[]>();
  for (const tunnel of tunnels.filter((t) => !filter || t.state === filter)) {
    const key = tunnel.target_host_id
      ? [tunnel.source_host_id, tunnel.target_host_id].sort().join()
      : `${tunnel.source_host_id},listener`;
    groups.set(key, [...(groups.get(key) ?? []), tunnel]);
  }
  const heading = (group: Tunnel[]) => {
    const [first] = group;
    const source = hostName(hostById.get(first.source_host_id));
    if (!first.target_host_id) return `${source}, listening`;
    return `${source} and ${hostName(hostById.get(first.target_host_id))}`;
  };

  return (
    <div className="p-6 lg:p-8">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h2 className="text-xl font-medium">Tunnels</h2>
        <div role="group" aria-label="Filter by state" className="flex flex-wrap gap-1">
          <button type="button" aria-pressed={!filter} className={`btn ${filter ? "" : "border-gold text-gold"}`} onClick={() => update({ state: null })}>
            All {tunnels.length}
          </button>
          {STATES.map((state) => (
            <button key={state} type="button" aria-pressed={filter === state} className={`btn ${filter === state ? "border-gold text-gold" : ""}`} onClick={() => update({ state })}>
              <StateMark state={state} /> {tunnels.filter((t) => t.state === state).length}
            </button>
          ))}
        </div>
      </header>
      {groups.size === 0 && <p className="muted">No tunnel is currently {filter}.</p>}
      {groups.size > 0 && (
        <div className="overflow-x-auto">
          <table className="w-full min-w-[56rem] text-left">
            <thead className="muted border-b border-blood text-xs">
              <tr>
                {["State", "Direction", "Kind", "State reported", "Verified", "Evidence", "Dependents"].map((name) => (
                  <th key={name} className="px-3 py-2 font-normal">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            {[...groups].map(([key, group]) => (
              <tbody key={key}>
                <tr>
                  <th colSpan={7} scope="rowgroup" className="px-3 pb-2 pt-6 font-medium">
                    {heading(group)}
                    {group.length > 1 && <span className="muted font-normal"> ({group.length} parallel)</span>}
                  </th>
                </tr>
                {group.map((tunnel) => {
                  const expanded = tunnel.id === selectedId;
                  const dependents = dependencies.filter((d) => d.depends_on_tunnel_id === tunnel.id).length;
                  return (
                    <Fragment key={tunnel.id}>
                      <tr className={`border-t border-blood/50 ${expanded ? "bg-blood/40" : "hover:bg-surface"}`}>
                        <td className="px-3 py-2">
                          <button
                            type="button"
                            className="hover:text-gold"
                            aria-expanded={expanded}
                            aria-label={`${tunnelKind(tunnel)}, ${tunnel.state}: ${expanded ? "hide" : "show"} details`}
                            onClick={() => select(expanded ? null : { type: "tunnel", id: tunnel.id })}
                          >
                            <StateMark state={tunnel.state} />
                          </button>
                        </td>
                        <td className="whitespace-nowrap px-3 py-2">
                          {hostName(hostById.get(tunnel.source_host_id))} →{" "}
                          {tunnel.target_host_id ? hostName(hostById.get(tunnel.target_host_id)) : <span className="muted">none</span>}
                        </td>
                        <td className="whitespace-nowrap px-3 py-2 font-mono text-xs">{tunnelKind(tunnel)}</td>
                        <td className="px-3 py-2">
                          {tunnel.state_updated_at ? <Time value={tunnel.state_updated_at} age /> : <span className="muted">never</span>}
                        </td>
                        <td className="px-3 py-2">
                          {tunnel.last_verified_at ? <Time value={tunnel.last_verified_at} age /> : <span className="muted">never probed</span>}
                        </td>
                        <td className="px-3 py-2">{tunnel.evidence_source}</td>
                        <td className="px-3 py-2 font-mono">{dependents}</td>
                      </tr>
                      {expanded && (
                        <tr className="bg-surface">
                          <td colSpan={7} className="px-3 py-5">
                            <div className="flex flex-wrap items-start gap-x-16 gap-y-5">
                              <TunnelFacts tunnel={tunnel} />
                              <div className="flex flex-col items-start gap-2">
                                <button type="button" className="btn btn-primary" onClick={() => open({ form: "tunnel-state", id: tunnel.id })}>
                                  Report state
                                </button>
                                <button type="button" className="btn" onClick={() => open({ form: "tunnel-edit", id: tunnel.id })}>
                                  Edit
                                </button>
                                <button type="button" className="btn" onClick={() => open({ form: "dependency", dependentId: tunnel.id })}>
                                  Add dependency
                                </button>
                                <Link className="link mt-1" to={path("topology", { sel: `tunnel:${tunnel.id}` })}>
                                  Show on topology
                                </Link>
                                <Link className="link" to={path("dependencies", { sel: `tunnel:${tunnel.id}` })}>
                                  Show in dependencies
                                </Link>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  );
                })}
              </tbody>
            ))}
          </table>
        </div>
      )}
    </div>
  );
}
