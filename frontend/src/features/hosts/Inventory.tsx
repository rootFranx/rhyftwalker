import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useNotes, useObservations } from "../../api/queries";
import type { Host } from "../../api/types";
import { LastSeen, TrustMark } from "../../components/trust";
import { hostName } from "../../graph/names";
import { useWorkspace, useWorkspacePath } from "../../state/workspace";
import { portReports } from "../evidence/Ports";

const ROWS = 100;

function groupBy<T>(items: T[], keyOf: (item: T) => string): Map<string, T[]> {
  const groups = new Map<string, T[]>();
  for (const item of items) {
    const group = groups.get(keyOf(item));
    if (group) group.push(item);
    else groups.set(keyOf(item), [item]);
  }
  return groups;
}

/** Every host at a glance, until one is chosen. */
export function Inventory({ hosts }: { hosts: Host[] }) {
  const { operation, interfaces } = useWorkspace();
  const path = useWorkspacePath();
  const observations = useObservations(operation.id);
  const notes = useNotes(operation.id);
  const [all, setAll] = useState(false);
  const shown = hosts.slice(0, all ? undefined : ROWS);

  const addresses = useMemo(() => groupBy(interfaces, (item) => item.host_id), [interfaces]);
  const reported = useMemo(() => groupBy(observations.data ?? [], (item) => item.entity_id), [observations.data]);
  const written = useMemo(() => groupBy(notes.data ?? [], (item) => item.entity_id), [notes.data]);

  return (
    <section aria-labelledby="inventory-heading" className="p-6 lg:p-8">
      <h2 id="inventory-heading" className="title">
        Hosts
      </h2>
      <p className="muted mb-5 mt-1">Choose one to see its interfaces, tunnels, evidence and reach.</p>
      <div className="overflow-x-auto">
        <table className="table min-w-[44rem]">
          <thead>
            <tr>
              {["Host", "Role", "Addresses", "Open ports", "Standing", "Last seen", "Notes"].map((name) => (
                <th key={name}>{name}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map((host) => {
              const reports = portReports(reported.get(host.id) ?? [], host.id).filter((item) => !item.goneSince);
              const open = [...new Set(reports.flatMap((item) => item.open))].sort((a, b) => a - b);
              return (
                <tr key={host.id}>
                  <td>
                    <Link className="link" to={path("hosts", { sel: `host:${host.id}` })}>
                      {hostName(host)}
                    </Link>
                    {host.is_important && <span className="ml-2 text-xs text-gold">important</span>}
                  </td>
                  <td>{host.primary_role === "unknown" ? <span className="muted">unknown</span> : host.primary_role}</td>
                  <td className="font-mono text-xs">
                    {addresses.get(host.id)?.map((item) => item.ip_address).join(", ") ?? <span className="muted font-sans text-sm">none</span>}
                  </td>
                  <td className="font-mono text-xs">
                    {open.length > 0 ? open.join(", ") : <span className="muted font-sans text-sm">{reports.length ? "none found" : "not scanned"}</span>}
                  </td>
                  <td>
                    <TrustMark record={host} />
                  </td>
                  <td>
                    <LastSeen record={host} />
                  </td>
                  <td className="font-mono text-xs">{written.get(host.id)?.length ?? ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {shown.length < hosts.length && (
        <button type="button" className="btn mt-4" onClick={() => setAll(true)}>
          Show all {hosts.length}
        </button>
      )}
    </section>
  );
}
